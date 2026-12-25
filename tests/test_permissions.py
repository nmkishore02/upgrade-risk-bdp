import pytest

from bdp.permissions import Clause, Entry, compare, load, permission_map
from conftest import EXAMPLES

GUARDS = """
pragma solidity ^0.8.20;
interface Authority { function canCall(address who, bytes4 sig) external view returns (bool); }
contract G {
    address owner; address keeper; Authority authority; bool ready; bool locked; mapping(bytes32 => uint) used; uint x; uint fee;
    mapping(address => uint) wards; mapping(address => bool) minters; mapping(address => bool) denied;
    mapping(address => uint) bal; mapping(bytes32 => mapping(address => bool)) roles;
    bytes32 constant OPS = "OPS";
    function plain() external { require(msg.sender == owner); x = 1; }
    function ward() external { require(wards[msg.sender] == 1); x = 1; }
    function allow() external { require(minters[msg.sender]); x = 1; }
    function deny() external { require(!denied[msg.sender]); x = 1; }
    function denyIf() external { if (denied[msg.sender]) revert(); x = 1; }
    function balance() external { require(bal[msg.sender] >= 5); x = 1; }
    function either() external { require(msg.sender == owner || msg.sender == keeper); x = 1; }
    function hole(uint a) external { require(msg.sender == owner || a == 7); x = 1; }
    function both() external { require(msg.sender == owner); require(minters[msg.sender]); x = 1; }
    function role() external { _role(OPS, msg.sender); x = 1; }
    function _role(bytes32 r, address who) internal view { if (!roles[r][who]) revert(); }
    function ext() external { require(authority.canCall(msg.sender, msg.sig)); x = 1; }
    function skip() external { if (msg.sender != owner) { fee = 1; } x = 1; }
    function notZero() external { require(msg.sender != address(0)); x = 1; }
    function notContract() external { require(msg.sender == tx.origin); x = 1; }
    function setup() external { require(!ready); ready = true; owner = msg.sender; }
    function claim(bytes32 id) external { require(used[id] == 0); used[id] = 1; x = 1; }
    function guarded() external { require(!locked); locked = true; x = 1; locked = false; }
}
"""


@pytest.fixture(scope="module")
def guards(tmp_path_factory):
    f = tmp_path_factory.mktemp("g") / "G.sol"
    f.write_text(GUARDS)
    return {s.split("(")[0]: e for s, e in permission_map(load(str(f), "G")).items()}


@pytest.mark.parametrize("name,who", [
    ("plain", "owner"), ("ward", "wards"), ("allow", "minters"), ("deny", "anyone"),
    ("denyIf", "anyone"), ("balance", "anyone"), ("either", "keeper or owner"), ("hole", "anyone"),
    ("both", "minters and owner"), ("role", "roles[OPS]"), ("ext", "authority.canCall"),
    ("skip", "anyone"), ("notZero", "anyone"), ("notContract", "anyone"),
    ("setup", "anyone (once)"), ("guarded", "anyone"), ("claim", "anyone")])
def test_who_can_call(guards, name, who):
    assert guards[name].who() == who


def entry(*clauses, **kw):
    return {"f()": Entry("f()", frozenset(Clause(c) for c in clauses), **kw)}


@pytest.mark.parametrize("old,new,kind", [
    ([["owner"]], [], "made_public"), ([["owner"]], [["owner", "keeper"]], "widened"),
    ([["owner"], ["role"]], [["owner"]], "widened"), ([["owner", "keeper"]], [["owner"]], "narrowed"),
    ([], [["owner"]], "narrowed"), ([["owner"]], [["keeper"]], "reassigned")])
def test_guard_comparison(old, new, kind):
    assert [c.kind for c in compare(entry(*old), entry(*new))] == [kind]


def kinds(new):
    old_map = permission_map(load(str(EXAMPLES / "VaultTokenV1.sol"), "VaultTokenV1"))
    changes = compare(old_map, permission_map(load(str(EXAMPLES / f"{new}.sol"), new)))
    return {(c.kind, c.subject) for c in changes}


def test_example_upgrades():
    assert kinds("VaultTokenV1") == set()
    assert kinds("VaultTokenV2Safe") == {("added_privileged", "setCap(uint256)")}
    assert kinds("VaultTokenV2Unsafe") == {
        ("made_public", "mint(address,uint256)"), ("lost_one_time", "initialize(address,uint256)"),
        ("exposed_state", "owner"), ("exposed_state", "totalSupply")}
