"""Explainable risk score: logistic regression over the Behavioral Delta Profile."""
from __future__ import annotations

import json
import math
from pathlib import Path

from .permissions import DANGEROUS

FEATURES = {
    "made_public": "restrictions removed or one-time functions made repeatable",
    "widened": "functions accepting more callers",
    "exposed_state": "protected data that anyone can now change",
    "public_dangerous": "unrestricted functions that gained dangerous operations",
    "privileged_dangerous": "privileged functions that gained dangerous operations",
    "new_privileged": "new powers for privileged accounts",
    "rules_broken": "rules broken by the upgrade",
    "single_account": "one key controls upgrades",
    "timelock_days": "days of upgrade delay",
}
# Hand-set starting point, used only until a model is trained on labelled upgrades.
PRIOR = {"bias": -3.0, "calibrated": False, "weights": {
    "made_public": 2.5, "widened": 1.2, "exposed_state": 1.5, "public_dangerous": 2.5, "privileged_dangerous": 0.8,
    "new_privileged": 0.4, "rules_broken": 1.8, "single_account": 0.8, "timelock_days": -0.3}}


def featurize(changes, rules=(), gov=None) -> dict[str, float]:
    n = lambda *kinds: sum(c.kind in kinds for c in changes)
    raw = {
        "made_public": n("made_public", "lost_one_time"),
        "widened": n("widened", "reassigned"),
        "exposed_state": n("exposed_state"),
        "public_dangerous": n("added_public_dangerous", "gained_dangerous_public"),
        "privileged_dangerous": n("gained_dangerous") + sum(
            c.kind == "added_privileged" and any(d in c.detail for d in DANGEROUS) for c in changes),
        "new_privileged": n("added_privileged"),
        "rules_broken": sum(r.verdict == "broken by upgrade" for r in rules),
        "single_account": float(bool(gov and gov.kind == "single account")),
        "timelock_days": gov.delay_seconds / 86400 if gov else 0.0,
    }
    # log scale: the tenth finding should not count as much as the first
    return {k: v if k == "single_account" else math.log2(1 + v) for k, v in raw.items()}


def code_version() -> str:
    """Fingerprint of everything that decides a feature's value."""
    import hashlib
    import inspect
    here, h = Path(__file__).parent, hashlib.sha256(inspect.getsource(featurize).encode())
    for name in ("permissions.py", "storage.py", "rules.py", "rules.sol.tmpl", "holders.py", "governance.py", "baseline.py"):
        h.update((here / name).read_bytes().replace(b"\r\n", b"\n"))     # same on every system
    return h.hexdigest()[:12]


def score(x: dict, model: dict = PRIOR) -> tuple[float, list[tuple[str, float]]]:
    parts = {k: model["weights"][k] * x[k] for k in FEATURES}
    z = model["bias"] + sum(parts.values())
    p = 1 / (1 + math.exp(-max(-60.0, min(60.0, z))))
    return p, sorted(((k, v) for k, v in parts.items() if abs(v) > 1e-9), key=lambda t: -abs(t[1]))


def _interval(k: int, n: int) -> list[float] | None:
    """Wilson 95% interval: honest about how little a handful of cases can show."""
    if not n:
        return None
    z, p = 1.96, k / n
    mid, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round((mid - half) / (1 + z * z / n), 3), round((mid + half) / (1 + z * z / n), 3)]


def metrics(y, pred, groups=None, scores=None) -> dict:
    tp = sum(1 for a, b in zip(y, pred) if a and b)
    fp = sum(1 for a, b in zip(y, pred) if b and not a)
    pos, neg = sum(map(bool, y)), sum(not a for a in y)
    out = {"precision": tp / (tp + fp) if tp + fp else None, "recall": tp / pos if pos else None,
           "f1": 2 * tp / (tp + fp + pos) if pos else None,
           "false_alarm_rate": fp / neg if neg else None, "false_alarm_95ci": _interval(fp, neg),
           "true_positives": tp, "false_positives": fp, "unsafe": pos, "safe": neg}
    if groups is not None:
        bad = {g for g, a in zip(groups, y) if a}
        hit = {g for g, a, b in zip(groups, y, pred) if a and b}
        out |= {"incidents_detected": f"{len(hit)} of {len(bad)}", "incidents_95ci": _interval(len(hit), len(bad))}
    if scores is not None and pos and neg:
        from sklearn.metrics import average_precision_score, roc_auc_score
        out |= {"roc_auc": round(float(roc_auc_score(y, scores)), 3),
                "average_precision": round(float(average_precision_score(y, scores)), 3)}
    return out


def _pipeline():
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    return make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced", alpha=2.0, max_iter=2000))


STRENGTHS = (2.0, 20.0, 200.0, 2000.0)


def _fit_from_prior(x, y, strength):
    """Logistic regression that is pulled towards the hand-set weights instead of towards zero.

    Same balanced loss and scaling as `_pipeline`. A weight only moves away from its starting value
    as far as the data supports. Returns (bias, weights) for unscaled features.
    """
    import numpy as np
    from scipy.optimize import minimize
    scale = x.std(0)
    scale[scale == 0] = 1
    z, start = x / scale, np.array([PRIOR["weights"][f] for f in FEATURES]) * scale
    each = np.where(y == 1, len(y) / (2 * (y == 1).sum()), len(y) / (2 * (y == 0).sum()))
    sign = np.where(y == 1, 1.0, -1.0)

    def loss(t):
        m = sign * (t[0] + z @ t[1:])
        g = -each * sign / (1 + np.exp(np.clip(m, -500, 500)))
        away = t[1:] - start
        return (each * np.logaddexp(0, -m)).sum() + strength / 2 * away @ away, np.r_[g.sum(), z.T @ g + strength * away]

    t = minimize(loss, np.r_[PRIOR["bias"], start], jac=True, method="L-BFGS-B").x
    return float(t[0]), t[1:] / scale


SHRINK = (1.0, 10.0, 100.0)


def _fit_signed(x, y, shrink):
    """Logistic regression from the data alone, told only the direction of each signal.

    A timelock may only lower the score and every other signal may only raise it. No expert weight is used.
    Returns (bias, weights) for unscaled features.
    """
    import numpy as np
    from scipy.optimize import minimize
    scale = x.std(0)
    scale[scale == 0] = 1
    z = x / scale
    each = np.where(y == 1, len(y) / (2 * (y == 1).sum()), len(y) / (2 * (y == 0).sum()))
    sign = np.where(y == 1, 1.0, -1.0)

    def loss(t):
        m = sign * (t[0] + z @ t[1:])
        g = -each * sign / (1 + np.exp(np.clip(m, -500, 500)))
        return (each * np.logaddexp(0, -m)).sum() + shrink / 2 * t[1:] @ t[1:], np.r_[g.sum(), z.T @ g + shrink * t[1:]]

    bounds = [(None, None)] + [(None, 0) if f == "timelock_days" else (0, None) for f in FEATURES]
    t = minimize(loss, np.zeros(len(FEATURES) + 1), jac=True, method="L-BFGS-B", bounds=bounds).x
    return float(t[0]), t[1:] / scale


def _choose(x, y, groups, seed, fit, options) -> float:
    """Picks a setting by cross-validation inside the given rows only."""
    import numpy as np
    from sklearn.metrics import roc_auc_score
    from sklearn.model_selection import StratifiedGroupKFold
    k = min(5, len(set(groups[y == 1])), len(set(groups[y == 0])))
    if k < 2:
        return options[-1]
    aucs = []
    for option in options:
        p = np.zeros(len(y))
        for tr, te in StratifiedGroupKFold(k, shuffle=True, random_state=seed).split(x, y, groups):
            b, w = fit(x[tr], y[tr], option)
            p[te] = b + x[te] @ w
        aucs.append(roc_auc_score(y, p))
    return options[int(np.argmax(aucs))]


def _choose_strength(x, y, groups, seed=0) -> float:
    """Picks the pull towards the starting weights by cross-validation inside the given rows only."""
    import numpy as np
    from sklearn.model_selection import StratifiedGroupKFold
    k = min(5, len(set(groups[y == 1])), len(set(groups[y == 0])))
    if k < 2:
        return STRENGTHS[-1]
    lost = dict.fromkeys(STRENGTHS, 0.0)
    for tr, te in StratifiedGroupKFold(k, shuffle=True, random_state=seed).split(x, y, groups):
        if len(set(y[tr])) < 2:
            continue
        for s in STRENGTHS:
            b, w = _fit_from_prior(x[tr], y[tr], s)
            m = np.where(y[te] == 1, 1, -1) * (b + x[te] @ w)
            lost[s] += (np.where(y[te] == 1, 1 / (y == 1).sum(), 1 / (y == 0).sum()) * np.logaddexp(0, -m)).sum()
    return min(STRENGTHS, key=lost.get)


def _auc_intervals(y, groups, systems: dict, against: str | None, draws=1000) -> dict:
    """95% bootstrap intervals for ROC AUC, resampling whole proxies because their upgrades are related."""
    import numpy as np
    from sklearn.metrics import roc_auc_score
    rnd, rows = np.random.default_rng(0), {g: np.flatnonzero(groups == g) for g in set(groups)}
    bad, good = (sorted({g for g, a in zip(groups, y) if a == c}) for c in (1, 0))
    got = {n: [] for n in systems}
    for _ in range(draws):
        i = np.concatenate([rows[g] for part in (bad, good) for g in rnd.choice(part, len(part))])
        for n, s in systems.items():
            got[n].append(roc_auc_score(y[i], s[i]))
    q = lambda v: [round(float(a), 3) for a in np.percentile(v, [2.5, 97.5])]
    return {n: {"auc_95ci": q(v)} | ({"auc_gain_over_baseline_95ci": q(np.array(v) - np.array(got[against]))}
                                     if against and n != against else {}) for n, v in got.items()}


def train(rows: list[dict], repeats=10) -> tuple[dict, dict]:
    """rows need FEATURES, `label` (1 unsafe), `proxy`; `baseline` is optional.

    Upgrades of one proxy always stay in the same fold, otherwise near-identical code would
    leak between training and test data and inflate the results. Out-of-fold scores are averaged
    over several random splits, because with few unsafe cases a single split is mostly luck.
    """
    import numpy as np
    from sklearn.model_selection import StratifiedGroupKFold

    if len({r.get("code", "") for r in rows}) > 1:
        raise ValueError("rows were profiled by different versions of the analysis code; profile them again")
    # other upgrades of a contract with a known incident cannot be assumed safe
    tainted = {str(r["proxy"]).lower() for r in rows if int(r["label"])}
    kept = [r for r in rows if int(r["label"]) or str(r["proxy"]).lower() not in tainted]
    x = np.array([[float(r[f]) for f in FEATURES] for r in kept])
    y = np.array([int(r["label"]) for r in kept])
    incident = np.array([str(r["proxy"]).lower() for r in kept])
    # contracts that share a vendor's code count as one group, like the upgrades of one proxy
    groups = np.array([str(r.get("group") or r["proxy"]).lower() for r in kept])
    unsafe_groups, safe_groups = len(set(groups[y == 1])), len(set(groups[y == 0]))
    k = min(5, unsafe_groups, safe_groups)
    if k < 2:
        raise ValueError("need unsafe and safe upgrades from at least two proxies each")

    def out_of_fold(columns):
        total, seen = np.zeros(len(y)), np.zeros(len(y))
        for seed in range(repeats):
            for tr, te in StratifiedGroupKFold(k, shuffle=True, random_state=seed).split(x, y, groups):
                if len(set(y[tr])) < 2:
                    continue
                total[te] += _pipeline().fit(x[tr][:, columns], y[tr]).predict_proba(x[te][:, columns])[:, 1]
                seen[te] += 1
        return total / np.maximum(seen, 1)

    def from_prior():
        total, chosen = np.zeros(len(y)), []
        for seed in range(repeats):
            for tr, te in StratifiedGroupKFold(k, shuffle=True, random_state=seed).split(x, y, groups):
                chosen.append(_choose_strength(x[tr], y[tr], groups[tr], seed))      # never sees the test fold
                b, w = _fit_from_prior(x[tr], y[tr], chosen[-1])
                total[te] += 1 / (1 + np.exp(-(b + x[te] @ w)))
        return total / repeats, {str(s): chosen.count(s) for s in STRENGTHS}

    def signed():
        total = np.zeros(len(y))
        for seed in range(repeats):
            for tr, te in StratifiedGroupKFold(k, shuffle=True, random_state=seed).split(x, y, groups):
                b, w = _fit_signed(x[tr], y[tr], _choose(x[tr], y[tr], groups[tr], seed, _fit_signed, SHRINK))
                total[te] += 1 / (1 + np.exp(-(b + x[te] @ w)))
        return total / repeats

    names, everything = list(FEATURES), list(range(len(FEATURES)))
    p = out_of_fold(everything)
    evaluate = lambda s, cut: metrics(y.tolist(), (s >= cut).tolist(), incident.tolist(), s.tolist())
    report = {"folds": k, "repeats": repeats, "dropped_same_proxy_as_incident": len(rows) - len(kept),
              "model": evaluate(p, 0.5)}
    if all(str(r.get("baseline", "")) != "" for r in kept):
        report["slither_baseline"] = evaluate(np.array([float(r["baseline"]) for r in kept]), 1)
        # same number of false alarms for both, so neither wins by simply raising more alerts
        budget = report["slither_baseline"]["false_positives"]
        cut = np.sort(p[y == 0])[::-1][min(budget, (y == 0).sum() - 1)]
        report["model_at_baseline_false_alarms"] = evaluate(p, float(np.nextafter(cut, 2)))
    # what each signal adds: score with that signal taken away
    signals = {"rules": ["rules_broken"], "governance": ["single_account", "timelock_days"]}
    signals["permissions"] = [f for f in names if f not in signals["rules"] + signals["governance"]]
    # hand-set weights never saw a label, so they show what the signals are worth without training
    prior = np.array([score({f: float(r[f]) for f in FEATURES}, PRIOR)[0] for r in kept])
    report["hand_set_weights"] = evaluate(prior, 0.5)
    informed, report["strengths_chosen"] = from_prior()
    report["from_hand_set_weights"] = evaluate(informed, 0.5)
    directed = signed()
    report["signed_from_data"] = evaluate(directed, 0.5)
    systems = {"model": p, "signed_from_data": directed, "from_hand_set_weights": informed, "hand_set_weights": prior}
    # the document's scope is Ethereum: the same out-of-fold scores, counted on Ethereum upgrades only
    eth = np.array([str(r.get("chain_id", "1")) == "1" for r in kept])
    if eth.any() and len(set(y[eth])) == 2:
        only = lambda s, cut: metrics(y[eth].tolist(), (s[eth] >= cut).tolist(), incident[eth].tolist(), s[eth].tolist())
        report["ethereum_only"] = {n: only(s, 0.5) for n, s in systems.items()}
        if "slither_baseline" in report:
            report["ethereum_only"]["slither_baseline"] = only(np.array([float(r["baseline"]) for r in kept]), 1)
    if "slither_baseline" in report:
        systems["slither_baseline"] = np.array([float(r["baseline"]) for r in kept])
    for n, extra in _auc_intervals(y, groups, systems, "slither_baseline" if len(systems) > 3 else None).items():
        report[n] |= extra
    report["without"] = {}
    for label, cols in signals.items():
        m = evaluate(out_of_fold([i for i in everything if names[i] not in cols]), 0.5)
        report["without"][label] = {f: m[f] for f in ("recall", "false_alarm_rate", "roc_auc")}
        less = np.array([score({f: 0.0 if f in cols else float(r[f]) for f in FEATURES}, PRIOR)[0] for r in kept])
        m = evaluate(less, 0.5)
        report.setdefault("hand_set_without", {})[label] = {f: m[f] for f in ("recall", "false_alarm_rate", "roc_auc")}
    report["out_of_fold"] = [{"proxy": r["proxy"], "tx": r.get("tx", ""), "label": int(r["label"]),
                              "score": round(float(v), 4), "from_hand_set": round(float(q), 4), "hand_set": round(float(h), 4),
                              "signed": round(float(d), 4), "baseline": float(r.get("baseline") or 0)}
                             for r, v, q, h, d in zip(kept, p, informed, prior, directed)]

    pipe = _pipeline().fit(x, y)
    scaler, lr = pipe[0], pipe[1]
    report["importance"] = dict(zip(FEATURES, map(float, lr.coef_[0])))     # per standard deviation
    report["present_in"] = {f: [int((x[y == c][:, i] > 0).sum()) for c in (1, 0)] for i, f in enumerate(FEATURES)}
    w = lr.coef_[0] / scaler.scale_                   # back to unscaled features
    report["planned_weights"] = {"bias": float(lr.intercept_[0] - (w * scaler.mean_).sum()),
                                 "weights": dict(zip(FEATURES, map(float, w)))}
    strength = _choose_strength(x, y, groups)
    bias, w = _fit_from_prior(x, y, strength)
    # `calibrated` means learned from data; the score ranks upgrades and is not a probability
    model = {"calibrated": True, "method": "from_hand_set_weights", "strength": strength, "trained_on": len(kept),
             "unsafe": int(y.sum()), "bias": bias, "weights": dict(zip(FEATURES, map(float, w)))}
    return model, report


def blind_test(first: dict, rows: list[dict]) -> dict:
    """Score incidents that were found after a model was finished, with that model left exactly as it was."""
    known = set(first["trained_on_incidents"])
    bad = {str(r["proxy"]).lower() for r in rows if int(r["label"])}
    kept = [r for r in rows if (int(r["label"]) and str(r["proxy"]).lower() not in known)
            or (not int(r["label"]) and str(r["proxy"]).lower() not in bad)]
    y, ids = [int(r["label"]) for r in kept], [str(r["proxy"]).lower() for r in kept]
    p = [score({f: float(r[f]) for f in FEATURES}, first)[0] for r in kept]
    b = [float(r["baseline"]) for r in kept]
    return {"model": metrics(y, [v >= .5 for v in p], ids, p), "slither_baseline": metrics(y, [v >= 1 for v in b], ids, b),
            "scores": {i: round(v, 3) for i, v, a in zip(ids, p, y) if a}}


def save(model: dict, path: str):
    Path(path).write_text(json.dumps(model, indent=2), encoding="utf8")


def read(path: str | None) -> dict:
    return json.loads(Path(path).read_text(encoding="utf8")) if path else PRIOR
