"""Command line: python -m bdp check | collect | features | train"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import baseline, collect, governance, holders, incidents, model, report, rules, sample, storage
from .permissions import compare, load, permission_map, solc_path


def _split(spec: str):
    """`path.sol:Name` or `path.sol`; leaves `mainnet:0x...` and `C:\\...` alone."""
    head, sep, tail = spec.rpartition(":")
    return (head, tail) if sep and tail.isidentifier() else (spec, None)


def _address(spec: str) -> str:
    tail = spec.rpartition(":")[2]
    return tail if tail.startswith("0x") and len(tail) == 42 else ""


def analyse(old_spec, new_spec, args, old_name=None, new_name=None):
    kw = {"etherscan_api_key": os.environ["ETHERSCAN_API_KEY"]} if "ETHERSCAN_API_KEY" in os.environ else {}
    (o, on), (n, nn) = _split(old_spec), _split(new_spec)
    old = load(o, old_name or on, solc_version=getattr(args, "old_solc", ""), **kw)
    new = load(n, new_name or nn, solc_version=getattr(args, "new_solc", ""), **kw)
    old_map, new_map = permission_map(old), permission_map(new)
    changes = compare(old_map, new_map)
    rpc_url = _own_node()
    # state as it was just before the upgrade
    block = args.block
    gov = governance.inspect(governance.Rpc(rpc_url, block or "latest"), args.proxy) \
        if args.proxy and rpc_url else None

    results, note = None, ""
    if args.no_rules:
        note = "They were switched off."
    elif args.proxy and not rpc_url:
        note = "Set BDP_RPC_URL or ALCHEMY_API_KEY to use an archive node to run them on a fork."
    elif not args.proxy and not args.init:
        note = "Pass --proxy for a deployed contract, or --init for a local one."
    else:
        init = rules.calldata(args.init[0], [_value(v) for v in args.init[1:]]) if args.init else ""
        ver = [rules.version_from_contract(c, _address(s)) for c, s in ((old, old_spec), (new, new_spec))]
        known, everyone = [], args.only_holder and bool(args.holder)
        if args.proxy and holders.is_token(ver[1].abi):
            at = block or int(sample.rpc([rpc_url], "eth_blockNumber"), 16)
            chain = int(sample.rpc([rpc_url], "eth_chainId"), 16)
            known = holders.everyone(chain, args.proxy, at, rpc_url)
            everyone = known is not None
            known = known or holders.find(chain, args.proxy, at, rpc_url)
        source = rules.generate(
            *ver, holders=known, complete=everyone, proxy=args.proxy or "", init_data=init, upgrade_data=args.upgrade_data or "",
            upgrader=args.upgrader or "", holder=args.holder or "", block=block,
            initializers=[s for m in (old_map, new_map) for s, e in m.items() if e.one_time])
        results = rules.run(source, rpc_url=rpc_url, runs=args.runs)
    # needs no execution, so it is reported even when the fuzzed rules were not run
    results = [*(results or ()), storage.check(old, new)]
    return old, new, changes, results, note, gov


def _value(v: str):
    if v in ("true", "false"):
        return v == "true"
    return int(v) if v.lstrip("-").isdigit() else bytes.fromhex(v[2:]) if v.startswith("0x") and len(v) != 42 else v


def cmd_check(args):
    old, new, changes, results, note, gov = analyse(args.old, args.new, args)
    m = model.read(args.model)
    p, parts = model.score(model.featurize(changes, results or (), gov), m)
    d = report.to_dict((old.name, new.name), p, parts, changes, results, gov, m, note)
    if args.baseline:
        d["slither_baseline"] = baseline.new_findings(old, new)
    out = Path(args.out)
    report.save(d, gov, out)
    print(f"{d['level']} risk, {p * 100:.0f}/100" + ("" if m["calibrated"] else " (starting weights, not trained)"))
    for c in changes:
        print(f"  [{c.severity}] {c.subject}: {c.before} -> {c.after}. {c.detail}")
    for r in results or ():
        if r.verdict != "holds":
            print(f"  [rule {r.verdict}] {rules.DESCRIPTIONS.get(r.rule, r.rule)}")
    if note:
        print("  Fuzzed rules were not run. " + note)
    print(f"Report: {out}")
    return 2 if args.fail_on and p * 100 >= args.fail_on else 0


def cmd_collect(args):
    api = collect.Etherscan(os.environ["ETHERSCAN_API_KEY"], args.chain)
    names, failed = {}, 0
    for proxy in Path(args.proxies).read_text(encoding="utf8").split():
        try:
            rows = collect.collect(api, proxy, names)
            print(f"{proxy}: {collect.write_rows(args.out, rows)} new upgrades")
        except RuntimeError as err:
            failed += 1
            print(f"{proxy}: {err}", file=sys.stderr)
    return 1 if failed else 0


def cmd_incidents(args):
    """Rebuild the unsafe set; the file is replaced so a corrected list never leaves stale rows."""
    rows, problems = incidents.confirm_all(args.list)
    Path(args.out).unlink(missing_ok=True)
    collect.write_rows(args.out, rows)
    print(f"{len(rows)} confirmed on chain, {sum(r['verified'] for r in rows)} with both sources verified")
    print(*problems, sep="\n")
    return 1 if problems else 0


def cmd_sample(args):
    sample.sample(args.out, args.target, seed=args.seed, budget=args.minutes * 60)


FEATURE_FIELDS = ["proxy", "tx", "label", *model.FEATURES, "baseline", "rules_run", "broken", "governance",
                  "rules_error", "error", "code"]


def _versions(r: dict):
    sample.use_cached_sources()
    return [load(f"sourcify-{r['chain_id']}:{r[k + '_impl']}", r[k + "_name"],
                 solc_version=r[k + "_solc"], export_dir=".cache") for k in ("old", "new")]


TRAINED = "data/model.json"
_alchemy_answers: dict[int, str] = {}
ALCHEMY = {1: "eth-mainnet", 10: "opt-mainnet", 56: "bnb-mainnet", 137: "polygon-mainnet", 42161: "arb-mainnet"}


def _own_node(chain=1) -> str:
    """The user's archive node: BDP_RPC_URL, or Alchemy through ALCHEMY_API_KEY. '' means none is set."""
    key = os.environ.get("ALCHEMY_API_KEY")
    if os.environ.get("BDP_RPC_URL") or not key or chain not in ALCHEMY:
        return os.environ.get("BDP_RPC_URL") or ""
    if chain not in _alchemy_answers:             # a key only works on the networks switched on for its app
        url = f"https://{ALCHEMY[chain]}.g.alchemy.com/v2/{key}"
        try:
            sample.rpc([url], "eth_chainId", tries=2)
            _alchemy_answers[chain] = url
        except RuntimeError:
            _alchemy_answers[chain] = ""
    return _alchemy_answers[chain]


def _rpc_url(r: dict) -> str:
    return _own_node(int(r["chain_id"])) or sample.ARCHIVES[int(r["chain_id"])]


def _rpc_urls(r: dict) -> list[str]:
    """The node for single reads, followed by the other public nodes of that chain as stand-ins."""
    spare = [] if _own_node(int(r["chain_id"])) else sample.FORKS.get(int(r["chain_id"]), [])
    return list(dict.fromkeys([_rpc_url(r), *spare]))


def profile(r: dict) -> dict:
    """Everything except the fuzzed rules: needs no chain access beyond a few governance reads."""
    old, new = _versions(r)
    changes, layout = compare(permission_map(old), permission_map(new)), storage.check(old, new)
    gov = governance.inspect_upgrade(governance.Rpc(_rpc_urls(r), int(r["block"]) - 1), r["proxy"], r["tx"])
    return model.featurize(changes, [layout], gov) | {
        "baseline": len(baseline.new_findings(old, new)), "rules_run": 0, "governance": gov.kind,
        "broken": layout.rule if layout.verdict == "broken by upgrade" else ""}


def _fuzz_all(old, new, r: dict, runs: int) -> list:
    """Fuzzed rules for one past upgrade, on the real chain state just before and after it."""
    block, chain = int(r["block"]), int(r["chain_id"])
    ver = [rules.version_from_contract(c, r[k]) for c, k in ((old, "old_impl"), (new, "new_impl"))]
    known, everyone = [], False
    if holders.is_token(ver[1].abi):
        known = holders.everyone(chain, r["proxy"], block, _rpc_url(r))
        everyone = known is not None
        known = known or holders.find(chain, r["proxy"], block - 1, _rpc_url(r))
    text = rules.generate(*ver, proxy=r["proxy"], block=block - 1, after_block=block, holders=known, complete=everyone,
                          initializers=[s for s, e in permission_map(new).items() if e.one_time])
    own = _own_node(chain)
    nodes = [own] if own else sample.FORKS.get(chain, [sample.ARCHIVES[chain]])
    start = int(r["new_impl"], 16)                    # spread upgrades over the nodes
    nodes = [nodes[(start + i) % len(nodes)] for i in range(len(nodes))] if len(nodes) > 1 else nodes * 2
    for i, node in enumerate(nodes):
        try:
            return rules.run(text, rpc_url=node, runs=runs, depth=16, timeout=240)
        except (RuntimeError, subprocess.TimeoutExpired):
            if i + 1 == len(nodes):
                raise


def fuzz(r: dict, runs: int) -> dict:
    found = _fuzz_all(*_versions(r), r, runs)
    return {"found": " ".join(x.rule for x in found if x.verdict == "broken by upgrade"),
            "already": " ".join(x.rule for x in found if x.verdict == "already broken")}


def cmd_worker(args):
    r = json.loads(sys.stdin.read())
    print("@@" + json.dumps(fuzz(r, args.runs) if args.step == "fuzz" else profile(r)))


def _in_process(r, step, runs=0) -> dict:
    """Each upgrade gets its own process, so one bad compile cannot stall or crash the run."""
    try:
        p = subprocess.run([sys.executable, "-m", "bdp", "worker", step, "--runs", str(runs)], input=json.dumps(r),
                           capture_output=True, text=True, encoding="utf8", timeout=700)
    except subprocess.TimeoutExpired:
        return {"error": "timed out"}
    found = [ln for ln in p.stdout.splitlines() if ln.startswith("@@")]
    if found:
        return json.loads(found[-1][2:])
    lines = [ln.strip() for ln in p.stderr.splitlines() if ln.strip()]
    text = [ln for ln in lines if "Error" in ln] or lines or ["no output"]
    return {"error": text[-1][:300]}


RULE_FIELDS = ["proxy", "tx", "found", "already", "error", "code"]


def cmd_rules(args):
    """Fuzzed rules for each upgrade, in their own file. Resumable; failures are tried again on a rerun."""
    code, out, kept = model.code_version(), Path(args.out), []
    if out.exists():
        with out.open(newline="", encoding="utf8") as f:
            kept = [r for r in csv.DictReader(f) if not r["error"] and r["code"] == code]
    done = {(r["proxy"], r["tx"]) for r in kept}
    todo = []
    for path in args.upgrades:
        with open(path, newline="", encoding="utf8") as f:
            todo += [r for r in csv.DictReader(f) if r["verified"] == "1" and (r["proxy"], r["tx"]) not in done]
    with out.open("w", newline="", encoding="utf8") as f, ThreadPoolExecutor(args.workers) as ex:
        w = csv.DictWriter(f, RULE_FIELDS)
        w.writeheader()
        w.writerows(kept)
        f.flush()
        jobs = {ex.submit(_in_process, r, "fuzz", args.runs): r for r in todo[:args.limit]}
        for fut in as_completed(jobs):
            if model.code_version() != code:
                ex.shutdown(cancel_futures=True)
                sys.exit("the analysis code changed during the run; run `rules` again")
            r, res = jobs[fut], fut.result()
            w.writerow({"proxy": r["proxy"], "tx": r["tx"], "code": code} | res)
            f.flush()
            print(r["proxy"], (res.get("error") or res["found"] or "ok")[:200], flush=True)


def _read_features(paths, rules_path, families="data/families.txt") -> list[dict]:
    """Join profiles with the fuzzed rules. An upgrade missing either part is marked with an error."""
    import pandas as pd
    read = lambda p: pd.read_csv(p, dtype=str, keep_default_na=False)
    rules_table = read(rules_path).drop_duplicates(["proxy", "tx"], keep="last")
    t = pd.concat([read(p) for p in paths], ignore_index=True)
    t = t.merge(rules_table[["proxy", "tx", "found", "error", "code"]], on=["proxy", "tx"], how="left",
                suffixes=("", "_rules"), indicator=True)
    again = t.duplicated(["proxy", "tx"]) & (t["error"] == "")
    t.loc[again, "error"] = "second upgrade of this proxy in one transaction"
    fine = t["error"] == ""
    t.loc[fine & (t["_merge"] == "left_only"), "error"] = "rules: not run"
    failed = fine & (t["_merge"] == "both") & (t["error_rules"] != "")
    t.loc[failed, "error"] = "rules: " + t.loc[failed, "error_rules"]
    t.loc[fine & (t["_merge"] == "both") & (t["error"] == "") & (t["code_rules"] != t["code"]), "error"] = "rules: other code version"
    group = {}
    if Path(families).exists():
        for line in Path(families).read_text(encoding="utf8").splitlines():
            if line and not line.startswith("#"):
                group |= dict.fromkeys(line.lower().split(), line.split()[0].lower())
    t["group"] = t["proxy"].str.lower().map(lambda p: group.get(p, p))
    rows = t.to_dict("records")
    for r in rows:
        if not r["error"]:
            broken = r["broken"].split() + r["found"].split()
            r |= {"rules_run": 1, "broken": " ".join(broken), "rules_broken": math.log2(1 + len(broken))}
    return rows


def cmd_features(args):
    """Profile every labelled, verified upgrade; failures are written out, never dropped silently."""
    with open(args.upgrades, newline="", encoding="utf8") as f:
        rows = [r for r in csv.DictReader(f) if r["label"] in ("0", "1") and r["verified"] == "1"]
    out, done = Path(args.out), set()
    if out.exists():
        with out.open(newline="", encoding="utf8") as f:
            kept = [r for r in csv.DictReader(f) if not (args.retry and r["error"])]
        done = {(r["proxy"], r["tx"]) for r in kept}
        if args.retry:
            with out.open("w", newline="", encoding="utf8") as f:
                w = csv.DictWriter(f, FEATURE_FIELDS)
                w.writeheader()
                w.writerows(kept)
    rows = [r for r in rows if (r["proxy"], r["tx"]) not in done][:args.limit]
    with ThreadPoolExecutor(4) as ex:          # before the workers start, so they do not race
        list(ex.map(solc_path, sorted({r[k] for r in rows for k in ("old_solc", "new_solc")})))
    def prefetch(address):
        try:
            sample.source(*address)
        except RuntimeError as err:
            print(err, flush=True)         # reported again, as that row's error
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(prefetch, sorted({(r["chain_id"], r[k]) for r in rows for k in ("old_impl", "new_impl")})))
    print("sources ready", flush=True)
    code = model.code_version()
    with out.open("a", newline="", encoding="utf8") as f, ThreadPoolExecutor(args.workers) as ex:
        w = csv.DictWriter(f, FEATURE_FIELDS)
        if out.stat().st_size == 0:
            w.writeheader()
        jobs = {ex.submit(_in_process, r, "profile"): r for r in rows}
        for fut in as_completed(jobs):
            r = jobs[fut]
            if model.code_version() != code:
                sys.exit("the analysis code changed during the run; delete the output and start again")
            res = {"proxy": r["proxy"], "tx": r["tx"], "label": r["label"], "error": "", "code": code} | fut.result()
            w.writerow(res)
            f.flush()
            print(res["proxy"], res["error"] or f"ok {res['governance']} {res['broken']}", flush=True)


def cmd_train(args):
    every = _read_features(args.features, args.rules)
    rows = [r for r in every if not r["error"]]
    names = {}
    if Path(args.incidents).exists():
        with open(args.incidents, newline="", encoding="utf8") as f:
            names = {(r["proxy"], r["tx"]): (r["source"].split(":")[0], r["chain_id"]) for r in csv.DictReader(f)}
    for r in rows:                               # the random sample is all Ethereum; incidents name their chain
        r["chain_id"] = names.get((r["proxy"], r["tx"]), ("", "1"))[1]
    m, rep = model.train(rows)
    rep["collected"], rep["skipped_with_errors"] = len(every), len(every) - len(rows)
    rep["skipped_unsafe"] = sum(r["label"] == "1" for r in every if r["error"])
    if Path(args.first).exists():
        rep["blind_test"] = model.blind_test(json.loads(Path(args.first).read_text(encoding="utf8")), rows)
    model.save(m, args.out)
    out = Path(args.results)
    out.mkdir(parents=True, exist_ok=True)
    (out / "evaluation.json").write_text(json.dumps(rep, indent=1), encoding="utf8")
    from . import plots
    plots.write(rep, m, out)
    if names:
        plots.incidents(rep, names, out)
    print((out / "comparison.md").read_text(encoding="utf8"))


def cmd_history(args):
    """One-page report for an upgrade in the dataset, using the real chain state around it."""
    found = []
    for path in ("data/unsafe.csv", "data/upgrades.csv"):
        with open(path, newline="", encoding="utf8") as f:
            found += [r for r in csv.DictReader(f) if args.tx.lower() == r["tx"].lower()
                      and (not args.proxy or args.proxy.lower() == r["proxy"].lower())]
    if not found:
        sys.exit(f"{args.tx} is not in the dataset")
    r = found[0]
    old, new = _versions(r)
    changes, results, note = compare(permission_map(old), permission_map(new)), [], ""
    if args.no_rules:
        note = "They were switched off."
    else:
        results = _fuzz_all(old, new, r, args.runs)
    results = [*results, storage.check(old, new)]
    gov = governance.inspect_upgrade(governance.Rpc(_rpc_urls(r), int(r["block"]) - 1), r["proxy"], r["tx"])
    m = model.read(args.model)
    p, parts = model.score(model.featurize(changes, results, gov), m)
    d = report.to_dict((old.name, new.name), p, parts, changes, results, gov, m, note)
    d["context"] = {"proxy": r["proxy"], "chain_id": r["chain_id"], "block": r["block"], "transaction": r["tx"],
                    "label": ("known unsafe: " if r["label"] == "1" else "") + r["source"]}
    d["slither_baseline"] = baseline.new_findings(old, new)
    report.save(d, gov, args.out)
    print(f"{d['level']} risk, {p * 100:.0f}/100. Reports: {args.out} (.html, .md, .json)")


def _load_env(path=".env"):
    """Read KEY=value lines from .env, so API keys need not be typed into every terminal."""
    if Path(path).is_file():
        for line in Path(path).read_text(encoding="utf8").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() and not key.lstrip().startswith("#") and value.strip():
                os.environ.setdefault(key.strip(), value.strip().strip('"\''))


def cmd_crosscheck(args):
    """Compare the dataset with the upgrade histories that Etherscan reports for the same proxies."""
    api = {}
    rows = [r for p in args.upgrades for r in csv.DictReader(open(p, newline="", encoding="utf8"))]
    out, found = [], 0
    for r in rows:
        chain = int(r["chain_id"])
        api.setdefault(chain, collect.Etherscan(os.environ["ETHERSCAN_API_KEY"], chain))
        try:
            history = api[chain].upgrades(r["proxy"])
            hit = any(h["block"] == int(r["block"]) and h["impl"].lower() == r["new_impl"].lower() for h in history)
            note = "" if hit else f"not among {len(history)} upgrades"
        except RuntimeError as e:
            hit, note = False, str(e)[:120]
            if "not supported for this chain" in note:
                hit, note = None, "this chain is not in the key's plan"
        found += bool(hit)
        out.append({"chain_id": chain, "proxy": r["proxy"], "block": r["block"], "new_impl": r["new_impl"],
                    "in_etherscan_history": "" if hit is None else int(hit), "note": note})
    with open(args.out, "w", newline="", encoding="utf8") as f:
        w = csv.DictWriter(f, list(out[0]))
        w.writeheader()
        w.writerows(out)
    asked = sum(r["in_etherscan_history"] != "" for r in out)
    print(f"{found} of {asked} dataset upgrades are in Etherscan's upgrade history of their proxy "
          f"({len(out) - asked} on chains the key does not cover) -> {args.out}")
    return 0 if found == asked else 1


def main(argv=None):
    _load_env()
    ap = argparse.ArgumentParser(prog="bdp", description=__doc__)
    sub = ap.add_subparsers(required=True)
    c = sub.add_parser("check", help="compare two versions and write a risk report")
    c.add_argument("old", help="file.sol:Name or mainnet:0xImplementation")
    c.add_argument("new")
    c.add_argument("--proxy", help="deployed proxy address (needs BDP_RPC_URL)")
    c.add_argument("--block", type=int, help="block just before the upgrade")
    c.add_argument("--init", nargs="+", metavar=("SIGNATURE", "ARG"), help="initializer for a local run")
    c.add_argument("--holder", help="an account holding tokens, enables the transfer rule")
    c.add_argument("--only-holder", action="store_true",
                   help="--holder is the only account with tokens, so its balance must equal the total supply")
    c.add_argument("--upgrade-data", help="calldata sent to the proxy with the upgrade")
    c.add_argument("--upgrader", help="account sending --upgrade-data")
    c.add_argument("--model", default=TRAINED if Path(TRAINED).exists() else None,
                   help="trained model JSON (default: data/model.json when it exists)")
    c.add_argument("--baseline", action="store_true", help="also list new Slither findings")
    c.add_argument("--no-rules", action="store_true")
    c.add_argument("--runs", type=int, default=64)
    c.add_argument("--fail-on", type=float, help="exit 2 at or above this score (for CI)")
    c.add_argument("--out", default="report.html")
    c.set_defaults(run=cmd_check)
    c = sub.add_parser("crosscheck", help="confirm the dataset against Etherscan (needs ETHERSCAN_API_KEY)")
    c.add_argument("upgrades", nargs="+")
    c.add_argument("--out", default="data/etherscan_check.csv")
    c.set_defaults(run=cmd_crosscheck)
    c = sub.add_parser("collect", help="fetch upgrade histories (needs ETHERSCAN_API_KEY)")
    c.add_argument("proxies", help="text file with one proxy address per line")
    c.add_argument("--chain", type=int, default=1)
    c.add_argument("--out", default="data/upgrades.csv")
    c.set_defaults(run=cmd_collect)
    c = sub.add_parser("sample", help="sample random mainnet upgrades, no API key needed")
    c.add_argument("--target", type=int, default=300, help="verified upgrades to collect")
    c.add_argument("--minutes", type=float, default=9)
    c.add_argument("--seed", type=int, default=1)
    c.add_argument("--out", default="data/upgrades.csv")
    c.set_defaults(run=cmd_sample)
    c = sub.add_parser("incidents", help="confirm known unsafe upgrades on chain")
    c.add_argument("--list", default="data/incident_upgrades.txt")
    c.add_argument("--out", default="data/unsafe.csv")
    c.set_defaults(run=cmd_incidents)
    c = sub.add_parser("features", help="profile every labelled upgrade")
    c.add_argument("upgrades")
    c.add_argument("--out", default="data/features.csv")
    c.add_argument("--workers", type=int, default=3)
    c.add_argument("--limit", type=int)
    c.add_argument("--retry", action="store_true", help="also redo upgrades that failed before")
    c.set_defaults(run=cmd_features)
    c = sub.add_parser("rules", help="fuzz the rules on a fork for every upgrade (slow, resumable)")
    c.add_argument("upgrades", nargs="+")
    c.add_argument("--out", default="data/rules.csv")
    c.add_argument("--runs", type=int, default=16)
    c.add_argument("--workers", type=int, default=4)
    c.add_argument("--limit", type=int)
    c.set_defaults(run=cmd_rules)
    c = sub.add_parser("history", help="one-page report for an upgrade in the dataset")
    c.add_argument("tx")
    c.add_argument("--proxy")
    c.add_argument("--model", default="data/model.json")
    c.add_argument("--runs", type=int, default=16)
    c.add_argument("--no-rules", action="store_true")
    c.add_argument("--out", default="report.html")
    c.set_defaults(run=cmd_history)
    c = sub.add_parser("worker", help="internal: one upgrade as JSON on stdin")
    c.add_argument("step", choices=["profile", "fuzz"])
    c.add_argument("--runs", type=int, default=16)
    c.set_defaults(run=cmd_worker)
    c = sub.add_parser("train", help="train and evaluate the risk model")
    c.add_argument("features", nargs="+")
    c.add_argument("--rules", default="data/rules.csv")
    c.add_argument("--results", default="results")
    c.add_argument("--incidents", default="data/unsafe.csv", help="names for the per-incident table")
    c.add_argument("--first", default="data/model_first.json", help="an earlier model, for the blind test")
    c.add_argument("--out", default="data/model.json")
    c.set_defaults(run=cmd_train)
    args = ap.parse_args(argv)
    return args.run(args) or 0
