import json
import random

import pytest

from bdp import cli, collect, governance, model
from bdp.governance import ADMIN_SLOT, Governance, inspect
from conftest import EXAMPLES, ROOT

P, A, B, EOA = ("0x" + c * 40 for c in "1234")
W = lambda v: (int(v, 16) if isinstance(v, str) else v).to_bytes(32, "big")


class FakeRpc:
    def __init__(self, admin=None, calls=None, code=None):
        self.admin, self.calls, self.codes = admin, calls or {}, code or {}

    def storage(self, a, slot):
        assert slot == ADMIN_SLOT
        return "0x" + (W(self.admin) if self.admin else b"\0" * 32).hex()

    def code(self, a): return self.codes.get(a.lower(), "0x6001")
    def call(self, to, sig): return self.calls.get((to.lower(), sig))


def test_governance_kinds():
    g = inspect(FakeRpc(A, {(A, "owner()"): W(EOA)}, {EOA: "0x"}), P)
    assert (g.kind, len(g.path)) == ("single account", 2)
    assert inspect(FakeRpc(EOA, code={EOA: "0xef0100" + "aa" * 20}), P).kind == "single account"
    safe = lambda t: {(A, "getThreshold()"): W(t), (A, "getOwners()"): W(32) + W(5) + W(0) * 5}
    g = inspect(FakeRpc(A, safe(3)), P)
    assert (g.kind, g.threshold, g.signers) == ("multisig", 3, 5)
    assert inspect(FakeRpc(A, safe(1)), P).kind == "single account"
    g = inspect(FakeRpc(None, {(P, "owner()"): W(A), (A, "getMinDelay()"): W(172800)}), P)
    assert (g.kind, g.delay_seconds) == ("timelock", 172800)
    assert inspect(FakeRpc(None), P).kind == "unknown"
    assert inspect(FakeRpc(None, {(P, "owner()"): W(0)}), P).kind == "none"


def test_past_upgrade_uses_the_real_sender():
    rpc = FakeRpc(None, {(A, "getThreshold()"): W(2), (A, "getOwners()"): W(32) + W(3)}, {EOA: "0x"})
    sent = lambda to: setattr(rpc, "request", lambda *a: {"result": {"from": EOA, "to": to}})
    sent(P)
    assert governance.inspect_upgrade(rpc, P, "0x1").kind == "single account"
    sent(A)
    g = governance.inspect_upgrade(rpc, P, "0x1")
    assert (g.kind, g.threshold) == ("multisig", 2)


def test_rpc_errors_hide_the_key():
    with pytest.raises(RuntimeError) as err:
        governance.Rpc("http://127.0.0.1:9/SECRET", tries=1).code(P)
    assert "SECRET" not in str(err.value)


class FakeSession:
    def get(self, url, timeout, params):
        assert params["chainid"] == 1
        if params["module"] == "logs":
            res = [{"blockNumber": hex(n), "timeStamp": "0x1", "transactionHash": f"0x{n}",
                    "topics": [collect.UPGRADED, "0x" + "0" * 24 + i[2:]]}
                   for n, i in ((1, A), (2, B), (3, B))]
        else:
            res = [{"ContractName": "V1" if params["address"] == A else ""}]
        return type("R", (), {"json": lambda s: {"status": "1", "message": "OK", "result": res}})()


def test_collect_pairs_and_append(tmp_path):
    api = collect.Etherscan("k", per_second=1e6, session=FakeSession())
    rows = collect.collect(api, P)
    assert [(r["block"], r["old_impl"], r["new_impl"], r["verified"]) for r in rows] == [(2, A, B, 0)]
    out = tmp_path / "u.csv"
    assert collect.write_rows(out, rows) == 1
    assert collect.write_rows(out, rows) == 0
    # the known topic hash of Upgraded(address)
    assert collect.UPGRADED == "0xbc7cd75a20ee27fd9adebab32041f755214dbc6bffa90cc0225b39da2e5c2d3b"


def synthetic(n, seed=1):
    """Made-up rows: they test the training code only and say nothing about real accuracy."""
    rnd = random.Random(seed)
    rows = []
    for i in range(n):
        bad = i % 5 == 0
        x = {f: 0.0 for f in model.FEATURES}
        x["made_public"] = float(bad and rnd.random() < .8)
        x["new_privileged"] = float(rnd.randint(0, 2))
        rows.append(x | {"label": int(bad), "proxy": f"p{i}", "baseline": rnd.randint(0, 1)})
    return rows


def test_training_learns_and_exports_same_scores():
    rows = synthetic(200)
    m, rep = model.train(rows)
    assert m["weights"]["made_public"] > 0
    assert rep["model"]["recall"] > .6 and rep["model"]["false_alarm_rate"] < .1
    assert "slither_baseline" in rep
    pipe = model._pipeline().fit([[r[f] for f in model.FEATURES] for r in rows], [r["label"] for r in rows])
    want = pipe.predict_proba([[rows[0][f] for f in model.FEATURES]])[0][1]
    assert model.score(rows[0], rep["planned_weights"])[0] == pytest.approx(want)
    import numpy as np
    bias, w = model._fit_from_prior(np.array([[r[f] for f in model.FEATURES] for r in rows]),
                                    np.array([r["label"] for r in rows]), m["strength"])
    assert m["bias"] == pytest.approx(bias) and list(m["weights"].values()) == pytest.approx(list(w))


def test_other_upgrades_of_an_incident_proxy_are_not_called_safe():
    rows = synthetic(100)
    bad = next(r for r in rows if r["label"])
    _, rep = model.train(rows + [bad | {"label": 0, "proxy": bad["proxy"].upper()}], repeats=2)
    assert rep["dropped_same_proxy_as_incident"] >= 1
    assert rep["model"]["unsafe"] == sum(r["label"] for r in rows)


def test_learning_from_prior_moves_only_as_far_as_data_and_strength_allow():
    import numpy as np
    rows = synthetic(200)
    x = np.array([[float(r[f]) for f in model.FEATURES] for r in rows])
    y = np.array([int(r["label"]) for r in rows])
    start = np.array([model.PRIOR["weights"][f] for f in model.FEATURES])
    far = lambda s: np.abs(model._fit_from_prior(x, y, s)[1] - start).sum()
    assert far(1e7) < .01 < far(2.0)
    assert model._choose_strength(x, y, np.array([r["proxy"] for r in rows])) in model.STRENGTHS


def test_figures_and_tables(tmp_path):
    from bdp import plots
    m, rep = model.train(synthetic(100), repeats=2)
    plots.write(rep, m, tmp_path)
    names = {p.name for p in tmp_path.iterdir()}
    assert {"comparison.csv", "comparison.md", "ablation.md", "roc_curve.png", "pr_curve.pdf",
            "feature_importance.png", "score_distribution.png"} <= names
    plots.incidents(rep | {"blind_test": {"scores": {"p0": .9}}}, {("p0", ""): ("Example", 1)}, tmp_path)
    assert "| Example | 1 |" in (tmp_path / "incidents.md").read_text() and "| 90 |" in (tmp_path / "incidents.md").read_text()
    assert m["method"] == "from_hand_set_weights" and rep["slither_baseline"]["auc_95ci"]
    assert rep["model_at_baseline_false_alarms"]["false_positives"] <= rep["slither_baseline"]["false_positives"]


def test_rows_without_rules_are_skipped_not_assumed_clean(tmp_path):
    (tmp_path / "f.csv").write_text("proxy,tx,label,broken,rules_broken,error,code\n"
                                    "a,1,0,,0,,v\nb,2,0,storage_layout_preserved,1,,v\nc,3,0,,0,,v\nd,4,0,,0,,v\n")
    (tmp_path / "r.csv").write_text("proxy,tx,found,already,error,code\na,1,,,,v\n"
                                    "b,2,outsider_cannot_mint,,,v\nc,3,,,timed out,v\n")
    rows = cli._read_features([tmp_path / "f.csv"], tmp_path / "r.csv")
    assert [bool(r["error"]) for r in rows] == [False, False, True, True]
    assert rows[1]["rules_broken"] == pytest.approx(1.585, abs=.001)


def test_training_refuses_mixed_code_versions():
    rows = [r | {"code": "a"} for r in synthetic(50)]
    rows[0]["code"] = "b"
    with pytest.raises(ValueError, match="different versions"):
        model.train(rows)


def test_training_refuses_too_little_data():
    with pytest.raises(ValueError):
        model.train([r | {"proxy": "same"} for r in synthetic(20)])


def test_timelock_lowers_and_single_key_raises():
    s = lambda g: model.score(model.featurize([], (), g))[0]
    assert s(Governance("timelock", delay_seconds=172800)) < s(None) < s(Governance("single account"))


@pytest.mark.parametrize("new,level,code", [("VaultTokenV2Safe", "Low", 0), ("VaultTokenV2Unsafe", "High", 2)])
def test_check_end_to_end(tmp_path, monkeypatch, new, level, code):
    out = tmp_path / "r.html"
    monkeypatch.chdir(tmp_path)                 # no data/model.json here, so the starting weights are used
    rc = cli.main(["check", str(EXAMPLES / "VaultTokenV1.sol:VaultTokenV1"), str(EXAMPLES / f"{new}.sol:{new}"),
                   "--init", "initialize(address,uint256)", EOA, "1000000", "--holder", EOA,
                   "--fail-on", "70", "--baseline", "--out", str(out)])
    d = json.loads(out.with_suffix(".json").read_text())
    assert (rc, d["level"], d["calibrated"]) == (code, level, False)
    assert f"{d['risk'] * 100:.0f}/100" in out.with_suffix(".md").read_text(encoding="utf8")
    assert "hand-set" in out.read_text() and "slither_baseline" in d


def test_blind_test_leaves_out_incidents_the_model_was_trained_on():
    rows = synthetic(40)
    first = model.PRIOR | {"trained_on_incidents": ["p0", "p5"]}
    rep = model.blind_test(first, rows + [dict(rows[1], proxy="p10", label=0)])
    assert rep["model"]["unsafe"] == 6 and rep["model"]["safe"] == 32 and set(rep["scores"]).isdisjoint({"p0", "p5"})


def test_same_vendor_code_shares_a_group(tmp_path):
    (tmp_path / "f.csv").write_text("proxy,tx,label,broken,rules_broken,error,code\nA,1,0,,0,,v\nb,2,0,,0,,v\nc,3,0,,0,,v\n")
    (tmp_path / "r.csv").write_text("proxy,tx,found,already,error,code\nA,1,,,,v\nb,2,,,,v\nc,3,,,,old\n")
    (tmp_path / "fam.txt").write_text("# comment\na B\n")
    rows = cli._read_features([tmp_path / "f.csv"], tmp_path / "r.csv", tmp_path / "fam.txt")
    assert [r["group"] for r in rows] == ["a", "a", "c"]
    assert rows[2]["error"] == "rules: other code version"


def test_own_node_settings(monkeypatch):
    monkeypatch.delenv("BDP_RPC_URL", raising=False)
    monkeypatch.delenv("ALCHEMY_API_KEY", raising=False)
    assert cli._own_node() == ""
    monkeypatch.setenv("ALCHEMY_API_KEY", "k")
    monkeypatch.setattr(cli, "_alchemy_answers", {})

    def answer(urls, method, tries):
        if "bnb" in urls[0]:
            raise RuntimeError("network not enabled")
        return "0x1"
    monkeypatch.setattr(cli.sample, "rpc", answer)
    assert cli._own_node(1) == "https://eth-mainnet.g.alchemy.com/v2/k"
    assert cli._own_node(56) == "" and cli._own_node(999) == ""      # falls back to the public nodes
    monkeypatch.setenv("BDP_RPC_URL", "http://mine")
    assert cli._own_node(56) == "http://mine"


def test_check_uses_the_trained_model_when_it_is_there(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    out = tmp_path / "r.html"
    cli.main(["check", str(EXAMPLES / "VaultTokenV1.sol:VaultTokenV1"), str(EXAMPLES / "VaultTokenV2Safe.sol:VaultTokenV2Safe"),
              "--init", "initialize(address,uint256)", EOA, "1000000", "--out", str(out)])
    assert json.loads(out.with_suffix(".json").read_text())["calibrated"] is True


def test_rate_limited_node_hands_over_to_the_next(monkeypatch):
    from bdp.governance import Rpc
    asked = []

    class Reply:
        def __init__(self, url):
            self.status_code = 429 if "busy" in url else 200
            self._body = {"error": "rate limit"} if "busy" in url else {"result": "0x1"}

        def json(self):
            return self._body

    rpc = Rpc(["http://busy", "http://free"])
    monkeypatch.setattr(rpc._s, "post", lambda url, **kw: asked.append(url) or Reply(url))
    assert rpc.request("eth_chainId")["result"] == "0x1" and rpc.request("eth_chainId")["result"] == "0x1"
    assert asked == ["http://busy", "http://free", "http://free"]      # it stays on the node that answered
    alone = Rpc("http://busy", tries=1)
    monkeypatch.setattr(alone._s, "post", lambda url, **kw: Reply(url))
    with pytest.raises(RuntimeError, match="rate limited"):
        alone.request("eth_chainId")


def test_etherscan_logs_are_paged_without_repeats():
    from bdp.collect import Etherscan
    events = [{"transactionHash": hex(i), "logIndex": "0x0", "blockNumber": hex(100 + i // 400)} for i in range(2300)]

    class Session:
        def get(self, url, params, timeout):
            page = [e for e in events if int(e["blockNumber"], 16) >= int(params["fromBlock"])][:1000]
            return type("R", (), {"json": lambda self: {"status": "1", "result": page}})()

    got = list(Etherscan("k", per_second=1000, session=Session()).logs("0xa", "0xt"))
    assert [e["transactionHash"] for e in got] == [e["transactionHash"] for e in events]


def test_env_file_fills_missing_keys_only(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text('# note\nETHERSCAN_API_KEY="abc"\nALCHEMY_API_KEY=\nBDP_RPC_URL=http://new\n')
    monkeypatch.delenv("ETHERSCAN_API_KEY", raising=False)
    monkeypatch.delenv("ALCHEMY_API_KEY", raising=False)
    monkeypatch.setenv("BDP_RPC_URL", "http://mine")
    cli._load_env(tmp_path / ".env")
    import os
    assert os.environ["ETHERSCAN_API_KEY"] == "abc" and "ALCHEMY_API_KEY" not in os.environ
    assert os.environ["BDP_RPC_URL"] == "http://mine"
