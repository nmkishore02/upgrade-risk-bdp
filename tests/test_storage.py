from bdp.permissions import load
from bdp.storage import conflicts, layout
from conftest import EXAMPLES


def slots(tmp_path, name, body):
    f = tmp_path / f"{name}.sol"
    f.write_text(f"pragma solidity ^0.8.20; contract {name} {{ {body} }}")
    return layout(load(str(f), name))


def test_layout_conflicts(tmp_path):
    old = slots(tmp_path, "A", "address owner; uint256 total; uint256[5] __gap;")
    ok = lambda n, body: conflicts(old, slots(tmp_path, n, body))
    assert ok("B", "address owner; uint256 total; uint256 cap; uint256[4] __gap;") == []
    assert ok("C", "address _owner; uint256 renamed; uint256[5] __gap;") == []
    assert ok("F", "address owner; uint256 total; uint8 flag;") == []
    assert ok("D", "bool paused; uint256 x; address owner; uint256 total;")          # inserted before
    assert ok("E", "address owner; address total; uint256[5] __gap;")                # type changed


def test_structs(tmp_path):
    old = slots(tmp_path, "S1", "struct P { uint a; bool b; } mapping(address => P) m; P one; uint last;")
    new = lambda n, body: conflicts(old, slots(tmp_path, n, body))
    assert new("S2", "struct Q { uint a; uint8 b; } mapping(address => Q) m; Q one; uint last;") == []
    assert new("S3", "struct P { uint a; bool b; } struct R { uint a; bool b; uint c; }"
                     "mapping(address => R) m; P one; uint last;") == []          # appended inside a mapping
    assert new("S4", "struct P { uint a; bool b; } struct R { address a; bool b; }"
                     "mapping(address => R) m; P one; uint last;")


def test_examples_keep_their_layout():
    v = {n: layout(load(str(EXAMPLES / f"{n}.sol"), n)) for n in ("VaultTokenV1", "VaultTokenV2Safe")}
    assert conflicts(v["VaultTokenV1"], v["VaultTokenV2Safe"]) == []
