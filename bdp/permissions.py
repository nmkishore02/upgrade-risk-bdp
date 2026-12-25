"""Permission map of a contract, and the permission difference between two versions.

For every state-changing entry point we derive its *guard*: a set of clauses that must
all hold (AND), where each clause is a set of principals any of which is accepted (OR).
An empty guard means anyone can call the function.

Known limits: authorisation by signature (ecrecover) is not modelled, and a check that
merely skips work instead of reverting is not counted as a guard.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from slither import Slither
from slither.core.cfg.node import NodeType
from slither.core.declarations import Function, SolidityVariable
from slither.core.solidity_types import ElementaryType
from slither.core.variables.local_variable import LocalVariable
from slither.core.variables.state_variable import StateVariable
from slither.slithir.operations import (
    Assignment, Binary, BinaryType, HighLevelCall, Index, InternalCall, LibraryCall,
    LowLevelCall, Member, Return, Send, SolidityCall, Transfer, TypeConversion, Unary, Unpack,
)
from slither.slithir.variables import Constant

Clause = frozenset  # of principal names
MAX_DEPTH = 14
IMPOSSIBLE = None  # "this value can never be true/false"


@dataclass
class Val:
    """What we know about a value: is it the caller, and what does its truth prove?"""
    name: str = ""
    is_sender: bool = False
    keyed: bool = False            # looked up using the caller's address
    root: str = ""                 # storage variable it lives in
    indexed: bool = False          # one entry of a mapping or array, not the whole variable
    if_true: frozenset | None = frozenset()
    if_false: frozenset | None = frozenset()
    unset_if_true: frozenset = frozenset()   # storage proven zero/false when this is true
    unset_if_false: frozenset = frozenset()


def _either(a, b):
    """Clauses guaranteed when at least one of two facts holds."""
    if a is IMPOSSIBLE:
        return b
    if b is IMPOSSIBLE:
        return a
    return frozenset(x | y for x in a for y in b)


def _both(a, b):
    return IMPOSSIBLE if a is IMPOSSIBLE or b is IMPOSSIBLE else a | b


def _norm(name: str) -> str:
    return name.lstrip("_")


@dataclass
class Entry:
    signature: str
    guard: frozenset = frozenset()
    one_time: bool = False
    writes: set = field(default_factory=set)
    effects: set = field(default_factory=set)

    @property
    def public(self) -> bool:
        return not self.guard

    def who(self) -> str:
        if self.public:
            return "anyone (once)" if self.one_time else "anyone"
        text = " and ".join(sorted(" or ".join(sorted(c)) for c in self.guard))
        return text + (" (once)" if self.one_time else "")


class _Walker:
    def __init__(self, contract):
        self.contract = contract
        self.guard: set = set()
        self.writes: set = set()
        self.effects: set = set()
        self.one_time = False
        self.need_unset: set = set()   # storage that must still be zero to get through
        self.resets: set = set()       # storage set back to zero (a lock, not an initializer)

    # -- values ---------------------------------------------------------------
    def val(self, v, env) -> Val:
        if isinstance(v, list):                        # inline array literal
            return Val("list")
        if v in env:
            return env[v]
        if isinstance(v, SolidityVariable):
            if v.name in ("msg.sender", "tx.origin"):
                return Val(v.name, is_sender=True)
            return Val(v.name)
        if isinstance(v, StateVariable):
            n = _norm(v.name)
            if v.is_constant:                          # e.g. a hashed storage slot or role id
                return Val(n)
            return Val(n, root=n, unset_if_false=frozenset([n]))
        if isinstance(v, Constant):
            if v.value is True or v.value is False:
                yes, no = (frozenset(), IMPOSSIBLE) if v.value else (IMPOSSIBLE, frozenset())
                return Val(str(v.value), if_true=yes, if_false=no)
            return Val(str(v.value))
        return Val(_norm(getattr(v, "name", None) or "?"))

    @staticmethod
    def _is_zero(v: Val) -> bool:
        return v.name in ("0", "0x0", "False")

    def _finish(self, out: Val, lvalue) -> Val:
        """A boolean looked up by caller address is an allow-list entry when true."""
        t = getattr(lvalue, "type", None)
        if out.keyed and isinstance(t, ElementaryType) and t.name == "bool":
            out.if_true = frozenset([Clause([out.name])])
        return out

    # -- operations -------------------------------------------------------------
    def _binary(self, ir, env) -> Val:
        a, b = self.val(ir.variable_left, env), self.val(ir.variable_right, env)
        if ir.type == BinaryType.ANDAND:
            return Val("cond", if_true=_both(a.if_true, b.if_true),
                       if_false=_either(a.if_false, b.if_false),
                       unset_if_true=a.unset_if_true | b.unset_if_true)
        if ir.type == BinaryType.OROR:
            return Val("cond", if_true=_either(a.if_true, b.if_true),
                       if_false=_both(a.if_false, b.if_false),
                       unset_if_false=a.unset_if_false | b.unset_if_false)
        if ir.type in (BinaryType.EQUAL, BinaryType.NOT_EQUAL):
            eq = Val("cond")
            for x, y in ((a, b), (b, a)):
                if x.root and not x.indexed and self._is_zero(y):
                    eq.unset_if_true = frozenset([x.root])
                if x.is_sender and not y.is_sender and not self._is_zero(y):
                    eq.if_true = frozenset([Clause([y.name])])
                elif x.keyed and isinstance(ir.variable_right, Constant) and x is a:
                    if y.name == "True":
                        eq.if_true, eq.if_false = x.if_true, x.if_false
                    elif y.name == "False":
                        eq.if_true, eq.if_false = x.if_false, x.if_true
                    elif not self._is_zero(y):       # wards[msg.sender] == 1
                        eq.if_true = frozenset([Clause([x.name])])
            if ir.type == BinaryType.NOT_EQUAL:
                eq.if_true, eq.if_false = eq.if_false, eq.if_true
                eq.unset_if_true, eq.unset_if_false = eq.unset_if_false, eq.unset_if_true
            return eq
        return Val("expr")

    def _call(self, ir, env, depth, stack) -> Val:
        fn = ir.function
        args = [self.val(a, env) for a in ir.arguments]
        if isinstance(fn, Function) and fn not in stack and depth < MAX_DEPTH:
            return self.walk(fn, args, depth + 1, stack | {fn})
        return Val("?")

    def _external(self, ir, env) -> Val:
        dest = self.val(ir.destination, env).name
        name = str(ir.function_name)
        if name in ("transfer", "transferFrom", "safeTransfer", "safeTransferFrom", "mint"):
            self.effects.add("moves tokens")
        out = Val(f"{dest}.{name}")
        if any(self.val(a, env).is_sender for a in ir.arguments):
            out.keyed = True
            out = self._finish(out, ir.lvalue)
        return out

    def step(self, ir, env, depth, stack, returns):
        out = None
        if isinstance(ir, Binary):
            out = self._binary(ir, env)
        elif isinstance(ir, Unary):
            v = self.val(ir.rvalue, env)
            out = Val("cond", if_true=v.if_false, if_false=v.if_true,
                      unset_if_true=v.unset_if_false, unset_if_false=v.unset_if_true)
        elif isinstance(ir, (Assignment, TypeConversion)):
            src = ir.rvalue if isinstance(ir, Assignment) else ir.variable
            v = self.val(src, env)
            out = Val(**vars(v))
        elif isinstance(ir, Index):
            base, key = self.val(ir.variable_left, env), self.val(ir.variable_right, env)
            shown = "caller" if key.is_sender else key.name
            keyed = base.keyed or key.is_sender
            # the caller key itself is implied, so drop it from the principal's name
            name = base.name if key.is_sender else f"{base.name}[{shown}]"
            out = self._finish(Val(name, keyed=keyed, root=base.root, indexed=True), ir.lvalue)
        elif isinstance(ir, Member):
            base = self.val(ir.variable_left, env)
            fld = _norm(str(ir.variable_right))
            fld = {"members": "hasRole"}.get(fld, fld)  # OpenZeppelin renamed this in v5
            if base.root:
                name, root = f"{base.name}.{fld}", f"{base.root}.{fld}"
            else:                                      # namespaced (ERC-7201) storage
                # OpenZeppelin StorageSlot wraps a single "value"; the slot is what matters
                name = root = base.name if fld == "value" else fld
                left = ir.variable_left
                if not (isinstance(left, LocalVariable) and left.is_storage):
                    root = ""
            out = self._finish(Val(name, keyed=base.keyed, root=root, indexed=base.indexed), ir.lvalue)
        elif isinstance(ir, LibraryCall) or isinstance(ir, InternalCall):
            out = self._call(ir, env, depth, stack)
        elif isinstance(ir, HighLevelCall):
            out = self._external(ir, env)
        elif isinstance(ir, LowLevelCall):
            if ir.function_name in ("delegatecall", "callcode"):
                self.effects.add("delegatecall")
            elif ir.function_name == "call":
                self.effects.add("arbitrary call")
        elif isinstance(ir, (Transfer, Send)):
            self.effects.add("sends ETH")
        elif isinstance(ir, SolidityCall):
            n = ir.function.name
            if n.startswith(("require", "assert")):
                cond = self.val(ir.arguments[0], env)
                self.require(cond.if_true, cond.unset_if_true)
            elif n.startswith(("selfdestruct", "suicide")):
                self.effects.add("selfdestruct")
            elif n.startswith("sstore"):
                self.effects.add("raw storage write")
            elif n.startswith("delegatecall"):
                self.effects.add("delegatecall")
        elif isinstance(ir, Return):
            returns.append([self.val(v, env) for v in ir.values if not isinstance(v, list)])
        elif isinstance(ir, Unpack):
            out = Val("?")

        lv = getattr(ir, "lvalue", None)
        if lv is None:
            return
        if not isinstance(ir, (Index, Member)):
            target = env.get(lv)
            if isinstance(lv, StateVariable):
                self.writes.add(_norm(lv.name))
                if isinstance(ir, Assignment) and self._is_zero(self.val(ir.rvalue, env)):
                    self.resets.add(_norm(lv.name))
            elif target is not None and target.root and not isinstance(lv, LocalVariable):
                self.writes.add(target.root)
        if out is not None and not isinstance(lv, StateVariable):
            env[lv] = out

    def require(self, clauses, unset=frozenset()):
        self.need_unset |= unset
        for c in clauses or ():
            if c != Clause(["tx.origin"]):
                self.guard.add(c)

    # -- functions ----------------------------------------------------------------
    @staticmethod
    def _reverts(node, depth=0) -> bool:
        """Does every path from this node revert (looking through straight-line code)?"""
        if any(isinstance(i, SolidityCall) and i.function.name.startswith("revert")
               for i in node.irs) or node.type == NodeType.THROW:
            return True
        return depth < 6 and len(node.sons) == 1 and node.type != NodeType.ENDIF \
            and _Walker._reverts(node.sons[0], depth + 1)

    def walk(self, fn, args, depth=0, stack=frozenset()) -> Val:
        if re.fullmatch(r"(re)?initializer|onlyInitializing", fn.name):
            self.one_time = True
        env = dict(zip(fn.parameters, args))
        returns: list = []
        for node in fn.nodes:
            for ir in node.irs:
                self.step(ir, env, depth, stack, returns)
            if node.type == NodeType.IF and node.irs:
                cond = self.val(node.irs[-1].value, env) if hasattr(node.irs[-1], "value") else Val()
                if node.son_true is not None and self._reverts(node.son_true):
                    self.require(cond.if_false, cond.unset_if_false)
                elif node.son_false is not None and self._reverts(node.son_false):
                    self.require(cond.if_true, cond.unset_if_true)
        if not returns:                                  # named return variables
            returns = [[self.val(v, env) for v in fn.returns if v.name]]
        firsts = [r[0] for r in returns if r]
        if not firsts:
            return Val("?")
        out = Val(**vars(firsts[0]))
        for other in firsts[1:]:
            out.if_true = _either(out.if_true, other.if_true)
            out.if_false = _either(out.if_false, other.if_false)
            out.is_sender = out.is_sender or other.is_sender
        return out


def _compile(target: str, kw: dict) -> Slither:
    path = Path(target)
    if not path.is_file():
        return Slither(target, **kw)
    path, here = path.resolve(), Path.cwd()
    if path.is_relative_to(here):
        return Slither(str(path.relative_to(here)), **kw)
    # crytic-compile cannot parse the "C:/..." names solc prints for files outside the
    # working directory, so compile those from their own folder.
    os.chdir(path.parent)
    try:
        return Slither(path.name, **kw)
    finally:
        os.chdir(here)


def solc_path(version: str) -> str:
    """Exact compiler for a verified contract, installed on first use."""
    import shutil

    from solc_select.solc_select import ARTIFACTS_DIR, install_artifacts
    exe = Path(".tools/solc").resolve() / version / ("solc.exe" if os.name == "nt" else "solc")
    if not exe.exists():
        built = Path(ARTIFACTS_DIR) / f"solc-{version}" / f"solc-{version}"
        for _ in range(3):                    # downloads can fail without raising
            if built.exists():
                break
            install_artifacts([version])
        else:
            raise RuntimeError(f"could not install solc {version}")
        exe.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(built, exe)
    return str(exe)


def load(target: str, name: str | None = None, solc_version: str = "", **kw):
    """Compile `target` (a file, or mainnet:0x... for verified source) and pick a contract."""
    path = os.environ["PATH"]
    if solc_version:                   # Slither only accepts a compiler called "solc"
        os.environ["PATH"] = str(Path(solc_path(solc_version)).parent) + os.pathsep + path
    try:
        slither = _compile(target, kw)
    finally:
        os.environ["PATH"] = path
    if name:
        found = slither.get_contract_from_name(name)
        if not found:
            raise ValueError(f"contract {name!r} not found in {target}")
        return found[0]
    concrete = [c for c in slither.contracts_derived if not c.is_interface and not c.is_library]
    if len(concrete) != 1:
        raise ValueError(f"{target} has several contracts, name one of: "
                         + ", ".join(sorted(c.name for c in concrete)))
    return concrete[0]


def permission_map(contract) -> dict[str, Entry]:
    out, once, resets = {}, {}, set()
    for fn in contract.functions_entry_points:
        if fn.view or fn.pure or fn.is_constructor or not fn.is_implemented:
            continue
        w = _Walker(contract)
        # top-level parameters are chosen by the caller, so their names carry no meaning
        w.walk(fn, [Val("arg") for _ in fn.parameters], 0, frozenset([fn]))
        sig = fn.solidity_signature if not (fn.is_fallback or fn.is_receive) else fn.name
        out[sig] = Entry(sig, frozenset(w.guard), w.one_time, w.writes, w.effects)
        once[sig] = w.need_unset & w.writes
        resets |= w.resets
    # A hand-written initializer needs a flag unset and sets it for good. If anything clears
    # the flag again it is a lock or a pause switch instead.
    for sig, flags in once.items():
        out[sig].one_time |= bool(flags - resets)
    return out


# -- comparison -----------------------------------------------------------------
@dataclass
class Change:
    kind: str
    severity: str
    subject: str
    before: str
    after: str
    detail: str


def _covers(strict: frozenset, loose: frozenset) -> bool:
    """True if anyone who passes `strict` also passes `loose`."""
    return all(any(s <= c for s in strict) for c in loose)


DANGEROUS = {"raw storage write", "delegatecall", "selfdestruct", "arbitrary call"}


def _authority_vars(pmap) -> set:
    names = {p for e in pmap.values() for c in e.guard for p in c} - {"arg", "this", "tx.origin"}
    return {re.split(r"[\[(]", n)[0] for n in names}


def _open_writes(pmap) -> dict[str, list]:
    out: dict[str, list] = {}
    for e in pmap.values():
        if e.public and not e.one_time:
            for v in e.writes:
                out.setdefault(v, []).append(e.signature)
    return out


def compare(old: dict[str, Entry], new: dict[str, Entry]) -> list[Change]:
    changes = []
    add = lambda *a: changes.append(Change(*a))
    authority = _authority_vars(old) | _authority_vars(new)

    for sig, n in new.items():
        o = old.get(sig)
        if o is None:
            if n.public and not n.one_time:
                risky = sorted(n.effects & DANGEROUS)
                if risky:
                    add("added_public_dangerous", "critical", sig, "-", n.who(),
                        "New function anyone can call performs " + ", ".join(risky))
            elif not n.public:
                strong = sorted(n.effects) + sorted(n.writes & authority)
                add("added_privileged", "medium" if strong else "low", sig, "-", n.who(),
                    "New privileged function" + (f" affecting {', '.join(strong)}" if strong else ""))
            else:
                add("added_initializer", "low", sig, "-", n.who(),
                    "New one-time initializer: run it in the upgrade transaction itself")
            continue
        if o.one_time and not n.one_time:
            add("lost_one_time", "critical" if n.public else "medium", sig, o.who(), n.who(),
                "Function could run once and is now repeatable")
        gained = sorted((n.effects - o.effects) & DANGEROUS)
        if gained:
            add("gained_dangerous_public" if n.public and not n.one_time else "gained_dangerous",
                "critical" if n.public and not n.one_time else "medium", sig, o.who(), n.who(),
                "Existing function now performs " + ", ".join(gained))
        if o.guard == n.guard:
            continue
        looser, tighter = _covers(o.guard, n.guard), _covers(n.guard, o.guard)
        if n.public and not n.one_time:
            add("made_public", "critical", sig, o.who(), n.who(), "Access restriction was removed")
        elif tighter:
            add("narrowed", "info", sig, o.who(), n.who(), "Fewer callers are accepted")
        elif looser:
            add("widened", "high", sig, o.who(), n.who(), "More callers are accepted")
        else:
            add("reassigned", "medium", sig, o.who(), n.who(), "A different principal is accepted")

    for sig, o in old.items():
        if sig not in new:
            add("removed", "info" if o.public else "low", sig, o.who(), "-", "Function was removed")

    # State only privileged callers could write before, and anyone can write now.
    before = _open_writes(old)
    known = {v for e in old.values() for v in e.writes}
    for var, sigs in sorted(_open_writes(new).items()):
        if var in before or not (var in known or var in authority):
            continue
        fresh = sorted(s for s in sigs if s not in old or not old[s].public or old[s].one_time)
        if fresh or var in authority:
            add("exposed_state", "critical" if var in authority else "high", var, "restricted",
                "anyone", "Now writable by anyone through " + ", ".join(fresh or sorted(sigs)))
        else:      # an already public function was rewritten; often shared internal code
            add("new_write_path", "medium", var, "restricted", "possibly anyone",
                "Rewritten public functions may now reach it: " + ", ".join(sorted(sigs)))
    order = ["critical", "high", "medium", "low", "info"]
    return sorted(changes, key=lambda c: (order.index(c.severity), c.kind, c.subject))
