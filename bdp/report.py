"""One-page HTML risk report and its JSON twin."""
from __future__ import annotations

import json
from dataclasses import asdict
from html import escape as e
from pathlib import Path

from .model import FEATURES

CSS = """
body{font:15px/1.5 system-ui,sans-serif;max-width:900px;margin:32px auto;padding:0 20px;color:#1c2330;background:#fff}
h1{font-size:22px;margin:0}h2{font-size:16px;margin:28px 0 8px}p{margin:6px 0}
.score{display:flex;gap:16px;align-items:center;margin:20px 0;padding:16px;border:1px solid #d5dae3;border-radius:8px}
.score b{font-size:34px}.note{color:#5a6477}.wrap{overflow-x:auto}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:6px 10px 6px 0;border-bottom:1px solid #e4e8ef;vertical-align:top}
th{font-weight:600;color:#5a6477}code{font:13px ui-monospace,Consolas,monospace;overflow-wrap:anywhere}
.critical,.high,.bad{color:#b3261e;font-weight:600}.medium{color:#8a5a00;font-weight:600}.ok{color:#1b6e3c}
@media print{body{margin:0}}
"""


def level(p: float) -> str:
    return "High" if p >= 0.7 else "Medium" if p >= 0.3 else "Low"


def _table(head, rows, empty):
    if not rows:
        return f"<p>{e(empty)}</p>"
    h = "".join(f"<th>{e(x)}</th>" for x in head)
    b = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="wrap"><table><tr>{h}</tr>{b}</table></div>'


def to_dict(names, p, parts, changes, rules, gov, model, rules_note="") -> dict:
    return {"old": names[0], "new": names[1], "risk": round(p, 4), "level": level(p),
            "calibrated": model["calibrated"],
            "reasons": [{"feature": k, "meaning": FEATURES[k], "contribution": round(v, 3)} for k, v in parts],
            "permission_changes": [asdict(c) for c in changes],
            "rules": None if rules is None else [dict(asdict(r), verdict=r.verdict) for r in rules],
            "rules_note": rules_note, "governance": asdict(gov) if gov else None}


def to_html(d: dict, gov) -> str:
    warn = f'<p class="note">{NOTE}</p>' if d["calibrated"] else (
        '<p class="note">This score uses hand-set starting weights, not weights learned from real '
        "upgrades. Treat it as a ranking aid, not a probability.</p>")
    reasons = _table(["Reason", "Effect on score"], [
        [e(r["meaning"].capitalize()), f'{"raises" if r["contribution"] > 0 else "lowers"} ({r["contribution"]:+.2f})']
        for r in d["reasons"]], "Nothing in this upgrade moved the score.")
    changes = _table(["Severity", "Where", "Before", "After", "What changed"], [
        [f'<span class="{c["severity"]}">{c["severity"]}</span>', f'<code>{e(c["subject"])}</code>',
         e(c["before"]), e(c["after"]), e(c["detail"])] for c in d["permission_changes"]],
        "No permission changes were found.")
    if d["rules"] is None:
        rules = f'<p>Rules were not run. {e(d["rules_note"])}</p>'
    else:
        from .rules import DESCRIPTIONS
        rules = (f'<p>Fuzzed rules were not run. {e(d["rules_note"])}</p>' if d["rules_note"] else "") + _table(["Rule", "Result", "Detail"], [
            [e(DESCRIPTIONS.get(r["rule"], r["rule"])),
             f'<span class="{"ok" if r["verdict"] == "holds" else "bad"}">{e(r["verdict"])}</span>',
             e(r["detail"]) if r["new"] == "fail" else ""] for r in d["rules"]], "No rule applied.")
    title = f'Upgrade risk: {e(d["old"])} to {e(d["new"])}'
    return (f'<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f"<title>{title}</title><style>{CSS}</style><h1>{title}</h1>"
            f'<div class="score"><b>{d["risk"] * 100:.0f}/100</b><span>{d["level"]} risk</span></div>{warn}{_context(d)}'
            f"<h2>Why</h2>{reasons}<h2>Permission changes</h2>{changes}<h2>Rule checks</h2>{rules}"
            f'<h2>Who controls upgrades</h2><p>{e(gov.describe() if gov else "Not checked")}</p></html>')


NOTE = ("The score ranks upgrades by risk; it is not the probability of an attack. Its weights start from expert "
        "judgement, and the few known incidents barely changed them.")


def _context(d) -> str:
    c = d.get("context")
    return "" if not c else (f'<p>Proxy <code>{e(c["proxy"])}</code>, chain {e(str(c["chain_id"]))}, '
                             f'block {e(str(c["block"]))}. Dataset label: {e(c["label"])}.</p>')


def _md_table(head, rows, empty) -> str:
    if not rows:
        return empty
    cell = lambda x: str(x).replace("|", "\\|").replace("\n", " ")
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head),
                      *("| " + " | ".join(map(cell, r)) + " |" for r in rows)])


def to_markdown(d: dict, gov) -> str:
    from .rules import DESCRIPTIONS
    c = d.get("context")
    parts = [f"# Upgrade risk: {d['old']} to {d['new']}", f"**{d['risk'] * 100:.0f}/100, {d['level'].lower()} risk**"]
    parts.append(NOTE if d["calibrated"] else "This score uses hand-set starting weights, not learned ones.")
    if c:
        parts.append(f"Proxy `{c['proxy']}`, chain {c['chain_id']}, block {c['block']}. Dataset label: {c['label']}.")
    parts += ["## Why", _md_table(["Reason", "Effect on score"], [
        [r["meaning"].capitalize(), f"{'raises' if r['contribution'] > 0 else 'lowers'} ({r['contribution']:+.2f})"]
        for r in d["reasons"]], "Nothing in this upgrade moved the score.")]
    parts += ["## Permission changes", _md_table(["Severity", "Where", "Before", "After", "What changed"], [
        [x["severity"], f"`{x['subject']}`", x["before"], x["after"], x["detail"]]
        for x in d["permission_changes"]], "No permission changes were found.")]
    parts += ["## Rule checks", f"Fuzzed rules were not run. {d['rules_note']}" if d["rules_note"] else "",
              _md_table(["Rule", "Result", "Detail"], [
                  [DESCRIPTIONS.get(r["rule"], r["rule"]), r["verdict"], r["detail"] if r["new"] == "fail" else ""]
                  for r in d["rules"] or []], "No rule applied.")]
    parts += ["## Who controls upgrades", gov.describe() if gov else "Not checked"]
    return "\n\n".join(p for p in parts if p) + "\n"


def save(d: dict, gov, path):
    """Writes the .html, .md and .json versions next to each other."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".html").write_text(to_html(d, gov), encoding="utf8")
    out.with_suffix(".md").write_text(to_markdown(d, gov), encoding="utf8")
    out.with_suffix(".json").write_text(json.dumps(d, indent=2), encoding="utf8")
