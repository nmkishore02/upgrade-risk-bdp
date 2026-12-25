"""Baseline: run Slither's own detectors on both versions and count what is new."""
from __future__ import annotations

from collections import Counter

from slither.detectors import all_detectors
from slither.detectors.abstract_detector import AbstractDetector


def _owner(element) -> str:
    """Contract a finding's element belongs to."""
    while element["type"] != "contract":
        element = element.get("type_specific_fields", {}).get("parent")
        if not element:
            return ""
    return element["name"]


def findings(contract) -> Counter:
    slither = contract.compilation_unit.core
    if not slither.detectors:
        for d in vars(all_detectors).values():
            if isinstance(d, type) and issubclass(d, AbstractDetector) and d is not AbstractDetector:
                slither.register_detector(d)
    mine = {c.name for c in [contract, *contract.inheritance]}
    out: Counter = Counter()
    for f in (f for group in slither.run_detectors() for f in group):
        if f["impact"] not in ("High", "Medium"):
            continue
        if not any(_owner(e) in mine for e in f["elements"]):
            continue                          # another contract in the same file
        fns = sorted({e["name"] for e in f["elements"] if e["type"] == "function"
                      and e["type_specific_fields"]["parent"]["name"] in mine})
        out[(f["impact"], f["check"], ", ".join(fns))] += 1
    return out


def new_findings(old, new) -> list[tuple[str, str, str]]:
    return sorted((findings(new) - findings(old)).elements())
