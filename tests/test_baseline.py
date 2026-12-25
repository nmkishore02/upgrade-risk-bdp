from bdp.baseline import findings, new_findings
from bdp.permissions import load

SRC = """
pragma solidity ^0.8.20;
contract Old { address o = msg.sender; function k(address payable a) external { require(msg.sender == o); selfdestruct(a); } }
contract New { address o = msg.sender; function k(address payable a) external { selfdestruct(a); } }
"""


def test_baseline_reports_only_this_contract(tmp_path):
    f = tmp_path / "B.sol"
    f.write_text(SRC)
    old, new = load(str(f), "Old"), load(str(f), "New")
    assert not any(check == "suicidal" for _, check, _ in findings(old))
    assert ("High", "suicidal", "k") in new_findings(old, new)
    assert new_findings(old, old) == []
