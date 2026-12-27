import pytest

from bdp.permissions import load
from bdp.rules import calldata, generate, parse, run, version_from_contract
from conftest import EXAMPLES

OWNER = "0x1111111111111111111111111111111111111111"


def check(new):
    v = [version_from_contract(load(str(EXAMPLES / f"{n}.sol"), n)) for n in ("VaultTokenV1", new)]
    init = calldata("initialize(address,uint256)", [OWNER, 10**24])
    return {r.rule: r for r in run(generate(*v, init_data=init, holder=OWNER, complete=True), runs=32, depth=16)}


def test_safe_upgrade_keeps_every_rule():
    res = check("VaultTokenV2Safe")
    assert len(res) == 10 and res["supply_equals_balances"].verdict == "holds"
    assert {r.verdict for r in res.values()} == {"holds"}


def test_unsafe_upgrade_breaks_expected_rules():
    broken = {n for n, r in check("VaultTokenV2Unsafe").items() if r.verdict == "broken by upgrade"}
    assert broken == {"initializer_cannot_run_again", "transfer_conserves_tokens",
                      "outsider_cannot_take_ownership", "outsider_cannot_mint"}


def test_balances_above_supply_are_found(tmp_path):
    """The new version hands out balances that the total supply does not include."""
    src = (EXAMPLES / "VaultTokenV2Safe.sol").read_text(encoding="utf8").replace("VaultTokenV2Safe", "Leaky")
    late = src.replace("function setCap(", "function drip() external { balanceOf[msg.sender] += 2 * totalSupply; }\n    function setCap(")
    assert late != src
    (tmp_path / "Leaky.sol").write_text(late, encoding="utf8")
    old = version_from_contract(load(str(EXAMPLES / "VaultTokenV1.sol"), "VaultTokenV1"))
    new = version_from_contract(load(str(tmp_path / "Leaky.sol"), "Leaky"))
    init = calldata("initialize(address,uint256)", [OWNER, 10**24])
    res = {r.rule: r.verdict for r in run(generate(old, new, init_data=init, holders=[OWNER]), runs=32, depth=8)}
    assert res["outsider_cannot_break_supply"] == "broken by upgrade"
    assert res["supply_covers_balances"] == res["outsider_cannot_mint"] == "holds"


def test_supply_that_does_not_equal_balances_is_found(tmp_path):
    """The new version's initializer step raises the supply without giving the tokens to anyone."""
    src = (EXAMPLES / "VaultTokenV2Safe.sol").read_text(encoding="utf8").replace("VaultTokenV2Safe", "Padded")
    padded = src.replace("function setCap(uint256 c) external onlyOwner { cap = c; }",
                         "function setCap(uint256 c) external onlyOwner { cap = c; totalSupply += c; }")
    assert padded != src
    (tmp_path / "Padded.sol").write_text(padded, encoding="utf8")
    old = version_from_contract(load(str(EXAMPLES / "VaultTokenV1.sol"), "VaultTokenV1"))
    new = version_from_contract(load(str(tmp_path / "Padded.sol"), "Padded"))
    text = generate(old, new, init_data=calldata("initialize(address,uint256)", [OWNER, 10**24]), holders=[OWNER],
                    complete=True, upgrade_data=calldata("setCap(uint256)", [5]), upgrader=OWNER)
    res = {r.rule: r.verdict for r in run(text, runs=8, depth=8)}
    assert res["supply_equals_balances"] == "broken by upgrade" and res["supply_covers_balances"] == "holds"


def test_network_failure_is_not_a_broken_rule():
    result = lambda reason: {"t:Fuzz_New": {"test_results": {
        "invariant_outsider_cannot_mint()": {"status": "Failure", "reason": reason}}},
        "t:Fuzz_Old": {"test_results": {"invariant_outsider_cannot_mint()": {"status": "Success"}}}}
    assert parse(result("total supply increased"))[0].verdict == "broken by upgrade"
    for reason in ("backend: failed to get storage", "", None):
        with pytest.raises(RuntimeError, match="inconclusive"):
            parse(result(reason))


def test_changed_admin_is_not_also_reported_as_an_open_hole():
    """The attacker rules compare with the state after the upgrade, not before it."""
    v = version_from_contract(load(str(EXAMPLES / "VaultTokenV1.sol"), "VaultTokenV1"))
    text = generate(v, v, init_data=calldata("initialize(address,uint256)", [OWNER, 1]))
    text = text.replace("bytes32(uint256(uint160(impl))));", "bytes32(uint256(uint160(impl))));\n"
                        "            vm.store(proxy, ADMIN_SLOT, bytes32(uint256(7)));", 1)
    broken = {r.rule for r in run(text, runs=8, depth=8) if r.verdict != "holds"}
    assert broken == {"admin_unchanged_by_upgrade"}
