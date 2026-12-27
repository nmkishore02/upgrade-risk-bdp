"""Rule (invariant) checks: run fixed rules on the old and new version with Foundry."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from string import Template

from eth_abi import encode
from eth_utils import keccak, to_checksum_address

IMPL_SLOT = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"
ATTACKER = "0x000000000000000000000000000000000BAD0001"

DESCRIPTIONS = {
    "admin_unchanged_by_upgrade": "The owner and proxy admin stay the same through the upgrade",
    "supply_unchanged_by_upgrade": "Total supply and the holder's balance stay the same through the upgrade",
    "initializer_cannot_run_again": "An outsider cannot run an initializer on the live proxy",
    "transfer_conserves_tokens": "A transfer (including to oneself) neither creates nor destroys tokens",
    "supply_equals_balances": "Total supply equals the sum of all balances",
    "supply_covers_balances": "Total supply is at least the sum of all known balances",
    "outsider_cannot_break_supply": "No call sequence by an outsider pushes known balances above total supply",
    "outsider_cannot_take_ownership": "No call sequence by an outsider changes the owner",
    "outsider_cannot_change_code": "No call sequence by an outsider changes the implementation or proxy admin",
    "outsider_cannot_mint": "No call sequence by an outsider raises total supply",
    "storage_layout_preserved": "Every existing state variable keeps its storage slot and type",
}


@dataclass
class RuleResult:
    rule: str
    old: str          # pass | fail | not needed (the new version passed)
    new: str
    detail: str = ""

    @property
    def verdict(self) -> str:
        if self.new == "pass":
            return "holds"
        return "broken by upgrade" if self.old == "pass" else "already broken"


@dataclass
class Version:
    """One implementation: its ABI plus either creation bytecode or a deployed address."""
    abi: list
    code: str = ""
    address: str = ""


def version_from_contract(contract, address: str = "") -> Version:
    unit = contract.compilation_unit.crytic_compile_compilation_unit
    source = unit.source_unit(contract.source_mapping.filename)
    code = source.bytecode_init(contract.name)
    if "__" in code and not address:
        raise ValueError(f"{contract.name} needs external libraries linked; pass a deployed address")
    return Version(source.abi(contract.name), code, address)


def _type(p) -> str:
    if p["type"].startswith("tuple"):
        inner = ",".join(_type(c) for c in p["components"])
        return f"({inner}){p['type'][5:]}"
    return p["type"]


def signature(fn) -> str:
    return f"{fn['name']}({','.join(_type(p) for p in fn['inputs'])})"


def calldata(sig: str, values) -> str:
    inner = sig[sig.index("(") + 1:-1]
    types = _split(inner)
    return (keccak(text=sig)[:4] + encode(types, values)).hex()


def _split(s: str) -> list[str]:
    parts, depth, cur = [], 0, ""
    for ch in s:
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
            continue
        depth += (ch == "(") - (ch == ")")
        cur += ch
    return parts + [cur] if cur else parts


def _default(t: str):
    if t.endswith("]"):
        base, n = t[:t.rindex("[")], t[t.rindex("[") + 1:-1]
        return [_default(base) for _ in range(int(n or 0))]
    if t.startswith("("):
        return tuple(_default(x) for x in _split(t[1:-1]))
    if t == "address":
        return ATTACKER
    if t == "bool":
        return True
    if t == "string":
        return "x"
    if t.startswith("bytes"):
        return b"" if t == "bytes" else b"\x01".ljust(int(t[5:]), b"\0")
    return 1


def _interface(abi) -> str:
    lines = []
    for fn in _writers(abi):
        if any(p["type"].startswith("tuple") for p in fn["inputs"]):
            continue
        args = [p["type"] + (" calldata" if re.search(r"\]$|^string$|^bytes$", p["type"]) else "")
                for p in fn["inputs"]]
        lines.append(f"    function {fn['name']}({', '.join(args)}) external;")
    return "\n".join(lines)


def _writers(abi):
    return [f for f in abi if f.get("type") == "function"
            and f.get("stateMutability") not in ("view", "pure")]


def _unit_rules(sigs: set, init_calls: list[str], holder: bool, tracked=(), whole_block=False, complete=False) -> str:
    out = ["""    function test_admin_unchanged_by_upgrade() public view {
        require(_owner() == ownerBefore, "owner changed or became unreadable");
        require(vm.load(proxy, ADMIN_SLOT) == adminBefore, "proxy admin changed");
    }"""]
    if "totalSupply()" in sigs:
        same_holder = "" if whole_block else '\n        require(_balance(HOLDER) == holderBefore, "holder balance changed");'
        out.append(f"""    function test_supply_unchanged_by_upgrade() public view {{
        require(_supply() == supplyBefore, "total supply changed");{same_holder}
    }}""")
    if tracked:
        if complete:
            out.append("""    function test_supply_equals_balances() public view {
        require(_held() == _supply(), "balances do not equal total supply");
    }""")
        out.append("""    function test_supply_covers_balances() public view {
        require(_held() <= _supply(), "balances exceed total supply");
    }""")
    if init_calls:
        calls = "\n".join(
            f'        vm.prank(ATTACKER); (ok, ) = proxy.call(hex"{c}"); require(!ok, "{s} succeeded");'
            for s, c in init_calls)
        out.append("    function test_initializer_cannot_run_again() public {\n        bool ok;\n"
                   + calls + "\n    }")
    if holder and {"transfer(address,uint256)", "balanceOf(address)", "totalSupply()"} <= sigs:
        out.append("""    function testFuzz_transfer_conserves_tokens(uint256 amount, bool toSelf) public {
        address to = toSelf ? HOLDER : ATTACKER;
        amount = amount % (_balance(HOLDER) + 1);
        uint256 held = _balance(HOLDER) + (toSelf ? 0 : _balance(to));
        uint256 supply = _supply();
        vm.prank(HOLDER);
        try Token(proxy).transfer(to, amount) {} catch { return; }
        uint256 change = _balance(HOLDER) + (toSelf ? 0 : _balance(to));
        require(change <= held && held - change <= amount, "tokens created");
        require(held - change == supply - _supply(), "balances no longer match supply");
    }""")
    return "\n".join(out)


def _attacker_checks(sigs: set, tracked=()) -> dict[str, str]:
    out = {"outsider_cannot_change_code": """
        require(vm.load(proxy, IMPL_SLOT) == implNow, "implementation changed");
        require(vm.load(proxy, ADMIN_SLOT) == adminStart, "proxy admin changed");"""}
    if "owner()" in sigs:
        out["outsider_cannot_take_ownership"] = """
        require(_owner() == ownerStart, "owner changed");"""
    if "totalSupply()" in sigs:
        out["outsider_cannot_mint"] = """
        require(_supply() <= supplyStart, "total supply increased");"""
    if tracked:
        out["outsider_cannot_break_supply"] = """
        require(_held() <= _supply(), "balances exceed total supply");"""
    return out


def generate(old: Version, new: Version, *, proxy="", init_data="", upgrade_data="", upgrader="",
             holder="", block: int | None = None, after_block: int | None = None,
             initializers=(), holders=(), complete=False) -> str:
    """Solidity source of the harness. `proxy` set means fork mode, otherwise local mode.

    With `after_block` the upgrade is not simulated: the new version is the real chain state
    at that block, which includes any initializer the upgrade transaction ran.
    Other transactions of that block may move tokens, so a single holder's balance is not compared then.
    `holders` are accounts whose balances are added up and compared with the total supply.
    `complete` says that they are all the holders there are, so the sum must equal the supply.
    """
    sigs = {signature(f) for f in old.abi + new.abi if f.get("type") == "function"}
    names = {s.split("(")[0] for s in initializers}
    tracked = list(dict.fromkeys(a.lower() for a in [holder, *holders] if a)) if "totalSupply()" in sigs else []
    holder = holder or (holders[0] if holders else "")
    init_calls = []
    for f in _writers(new.abi):
        if f["name"] in names or re.match(r"(re)?init(ialize)?($|[A-Z0-9_])", f["name"]):
            sig = signature(f)
            init_calls.append((sig, calldata(sig, [_default(_type(p)) for p in f["inputs"]])))
    addr = lambda a: to_checksum_address(a) if a else "address(0)"
    clean = lambda h: h.removeprefix("0x")
    if proxy:
        at = f", {block}" if block else ""
        deploy = (f'        vm.createSelectFork("chain"{at});\n'
                  f"        proxy = {addr(proxy)};")
    else:
        deploy = (f'        proxy = address(new LocalProxy(_create(hex"{clean(old.code)}"), '
                  f'hex"{clean(init_data)}"));')
    if after_block:
        upgrade = f'            vm.createSelectFork("chain", {after_block});'
        return _render(new, sigs, init_calls, deploy, upgrade, addr(holder), bool(holder), tracked, True, complete and bool(tracked))
    impl = addr(new.address) if new.address else f'_create(hex"{clean(new.code)}")'
    upgrade = ("            address impl = " + impl + ";\n"
               "            vm.store(proxy, IMPL_SLOT, bytes32(uint256(uint160(impl))));")
    if upgrade_data:
        upgrade += (f"\n            vm.prank({addr(upgrader)});\n"
                    f'            (bool ok, ) = proxy.call(hex"{clean(upgrade_data)}");\n'
                    '            require(ok, "upgrade call failed");')
    return _render(new, sigs, init_calls, deploy, upgrade, addr(holder), bool(holder), tracked, False, complete and bool(tracked))


def _render(new, sigs, init_calls, deploy, upgrade, holder, has_holder, tracked=(), whole_block=False, complete=False) -> str:
    checks = _attacker_checks(sigs, tracked)
    text = (Path(__file__).parent / "rules.sol.tmpl").read_text(encoding="utf8")
    return Template(text).substitute(
        interface=_interface(new.abi), impl_slot=IMPL_SLOT, holder=holder, deploy=deploy,
        upgrade=upgrade, track="".join(f"        tracked.push({to_checksum_address(a)});\n" for a in tracked)
        + ("        tracked.push(ATTACKER);" if tracked else ""),
        unit_rules=_unit_rules(sigs, init_calls, has_holder, tracked, whole_block, complete),
        quick_rules="".join(checks.values()).lstrip("\n"),
        attacker_rules="\n".join(f"    function invariant_{n}() public view {{{body}\n    }}"
                                 for n, body in checks.items()))


def run(source: str, *, rpc_url="", runs=64, depth=32, seed="0x1", forge="forge", solc=None,
        timeout=300) -> list[RuleResult]:
    solc, forge = solc or shutil.which("solc"), shutil.which(forge) or forge
    with tempfile.TemporaryDirectory(prefix="bdp-") as tmp:
        root = Path(tmp)
        (root / "test").mkdir()
        (root / "test" / "Rules.t.sol").write_text(source, encoding="utf8")
        pin = f'solc = "{Path(solc).as_posix()}"\noffline = true\n' if solc else ""
        (root / "foundry.toml").write_text(
            f'[profile.default]\nsrc = "test"\nlibs = []\n{pin}'
            f'[fuzz]\nruns = {runs * 4}\nseed = "{seed}"\n'
            f"[invariant]\nruns = {runs}\ndepth = {depth}\nfail_on_revert = false\n"
            # throttled, because free endpoints refuse bursts; the URL itself stays in the environment
            + ('[rpc_endpoints]\nchain = { endpoint = "${BDP_RPC_URL}", retries = 8, retry_backoff = 1500, '
               'compute_units_per_second = 200 }\n' if rpc_url else ""))
        env = dict(os.environ, **({"BDP_RPC_URL": rpc_url} if rpc_url else {}))
        def forge_test(match):
            p = subprocess.run([forge, "test", "--json", "--root", str(root), "--match-contract", match],
                               env=env, cwd=root, text=True, capture_output=True, timeout=timeout, encoding="utf8")
            start = p.stdout.find("{")
            if start < 0:
                raise RuntimeError("forge failed:\n" + _redact(p.stderr[-3000:] + p.stdout[-1000:], rpc_url))
            return json.JSONDecoder().raw_decode(p.stdout[start:])[0]

        quick = parse(forge_test("Unit_New|Quick_New"), rpc_url)
        if all(r.new == "pass" for r in quick):
            names = re.findall(r"function invariant_(outsider\w+)", source)
            return sorted([r for r in quick if r.rule != "all"]
                          + [RuleResult(n, "not needed", "pass") for n in names], key=lambda r: r.rule)
        # something broke: test every rule separately, on the old version too
        return parse(forge_test("Unit_|Fuzz_"), rpc_url)


def _redact(text: str, secret: str) -> str:
    return text.replace(secret, "<rpc>") if secret else text


# Every message a rule can fail with. Any other failure (a dropped connection, for instance)
# says nothing about the contract and must not be counted against it.
OWN_FAILURES = re.compile(
    r"owner changed|proxy admin changed|implementation changed|total supply (changed|increased)"
    r"|holder balance changed|tokens created|balances no longer match supply|balances exceed total supply|balances do not equal total supply|\) succeeded")


def parse(report: dict, rpc_url="") -> list[RuleResult]:
    seen: dict[str, dict] = {}
    for suite, body in report.items():
        side = "old" if suite.endswith("_Old") else "new"
        for test, r in body["test_results"].items():
            name = re.sub(r"^(testFuzz|test|invariant)_|\(.*$", "", test)
            if name.startswith("setUp"):
                raise RuntimeError(f"could not set up the {side} version: "
                                   + _redact(str(r.get("reason")), rpc_url))
            if r["status"] != "Success" and not OWN_FAILURES.search(str(r.get("reason"))):
                raise RuntimeError(f"{name} was inconclusive on the {side} version: "
                                   + _redact(str(r.get("reason")), rpc_url)[:200])
            seen.setdefault(name, {})[side] = (
                "pass" if r["status"] == "Success" else "fail", r.get("reason") or "")
    return [RuleResult(n, s.get("old", ("not needed",))[0], s["new"][0], s["new"][1]) for n, s in sorted(seen.items())]
