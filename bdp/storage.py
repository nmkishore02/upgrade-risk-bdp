"""Storage layout check: does every variable of the old version keep its slot in the new one?

Limits: only declared state variables are compared. Namespaced (ERC-7201) structs and raw
sstore slots do not appear in the declared layout.
"""
from __future__ import annotations

from dataclasses import dataclass

from slither.core.declarations import Contract, Structure
from slither.core.solidity_types import ArrayType, MappingType, UserDefinedType

from .rules import RuleResult

RULE = "storage_layout_preserved"


@dataclass(frozen=True)
class Slot:
    name: str
    type: str
    slot: int
    offset: int
    size: int
    shape: object = None

    @property
    def start(self) -> int:
        return self.slot * 32 + self.offset

    @property
    def is_gap(self) -> bool:
        return "gap" in self.name.lower()


def _shape(t, seen=()):
    """How a type sits in storage, ignoring names: where a struct is declared does not matter."""
    if isinstance(t, MappingType):
        return ("mapping", _shape(t.type_from, seen), _shape(t.type_to, seen))
    if isinstance(t, ArrayType):
        return ("array", str(t.length_value), _shape(t.type, seen))
    if isinstance(t, UserDefinedType):
        if isinstance(t.type, Structure):
            if t.type in seen:
                return ("struct", t.type.name)
            return ("struct", *(_shape(m.type, (*seen, t.type)) for m in t.type.elems_ordered))
        return "address" if isinstance(t.type, Contract) else f"uint{t.storage_size[0] * 8}"
    return {"bool": "uint8", "address payable": "address"}.get(str(t), str(t))


def _compatible(old, new, in_mapping=False) -> bool:
    """A struct may gain fields at its end, but only where nothing sits behind it."""
    if isinstance(old, str) or isinstance(new, str) or old[0] != new[0]:
        return old == new
    if old[0] == "mapping":
        return old[1] == new[1] and _compatible(old[2], new[2], True)
    if old[0] == "array":
        return old[1] == new[1] and _compatible(old[2], new[2])
    return (len(old) == len(new) or in_mapping and len(new) > len(old)) \
        and all(_compatible(x, y) for x, y in zip(old[1:], new[1:]))


def layout(contract) -> list[Slot]:
    unit, out = contract.compilation_unit, []
    for v in contract.storage_variables_ordered:
        slot, offset = unit.storage_layout_of(contract, v)
        out.append(Slot(v.name, str(v.type), slot, offset, v.type.storage_size[0], _shape(v.type)))
    return sorted(out, key=lambda s: s.start)


def conflicts(old: list[Slot], new: list[Slot]) -> list[str]:
    """Problems only: a plain rename, or new variables taken from a gap, are fine."""
    out, by_name = [], {s.name.lstrip("_"): s for s in new}
    at = {s.start: s for s in new}
    for o in old:
        if o.is_gap:
            continue
        n, moved = at.get(o.start), by_name.get(o.name.lstrip("_"))
        if n and n.name.lstrip("_") == o.name.lstrip("_"):
            if not _compatible(o.shape, n.shape):
                out.append(f"{o.name} changed type from {o.type} to {n.type}")
        elif moved:
            out.append(f"{o.name} moved from slot {o.slot} to slot {moved.slot}")
        elif n and not _compatible(o.shape, n.shape):
            out.append(f"slot {o.slot} held {o.name} ({o.type}) and is now {n.name} ({n.type})")
        elif not n and any(s.start < o.start + o.size and o.start < s.start + s.size for s in new):
            out.append(f"slot {o.slot} of {o.name} now overlaps another variable")
    return out


def check(old, new) -> RuleResult:
    """Same result type as the fuzzed rules. The old version trivially passes against itself."""
    found = conflicts(layout(old), layout(new))
    return RuleResult(RULE, "pass", "fail" if found else "pass", "; ".join(found[:5]))
