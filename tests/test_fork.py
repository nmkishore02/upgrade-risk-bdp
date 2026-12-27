"""Fork mode and governance against a real local chain."""
import json
import shutil
import socket
import subprocess
import time

import pytest
from eth_abi import encode

from bdp import cli
from bdp.governance import Rpc, inspect
from bdp.permissions import load
from bdp.rules import calldata, version_from_contract
from conftest import EXAMPLES

pytestmark = pytest.mark.skipif(not shutil.which("anvil"), reason="anvil not installed")
PROXY = """
pragma solidity ^0.8.20;
contract P {
    constructor(address i, bytes memory d) {
        assembly { sstore(0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc, i) }
        (bool ok, ) = i.delegatecall(d); require(ok);
    }
    fallback() external payable { assembly {
        calldatacopy(0, 0, calldatasize())
        let ok := delegatecall(gas(), sload(0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc), 0, calldatasize(), 0, 0)
        returndatacopy(0, 0, returndatasize())
        if iszero(ok) { revert(0, returndatasize()) }
        return(0, returndatasize()) } }
}
"""


@pytest.fixture(scope="module")
def chain():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    p = subprocess.Popen([shutil.which("anvil"), "--port", str(port), "--silent"])
    rpc = Rpc(f"http://127.0.0.1:{port}")
    for _ in range(100):
        try:
            rpc.request("eth_chainId")
            break
        except RuntimeError:
            time.sleep(.1)
    yield rpc, f"http://127.0.0.1:{port}"
    p.kill()
    p.wait()


def deploy(rpc, sender, code):
    tx = rpc.request("eth_sendTransaction", {"from": sender, "data": "0x" + code, "gas": hex(8_000_000)})["result"]
    for _ in range(50):
        receipt = rpc.request("eth_getTransactionReceipt", tx)["result"]
        if receipt:
            assert receipt["status"] == "0x1"
            return receipt["contractAddress"], int(receipt["blockNumber"], 16)
        time.sleep(.1)
    raise AssertionError("not mined")


def test_check_on_fork(chain, tmp_path, monkeypatch):
    rpc, url = chain
    owner = rpc.request("eth_accounts")["result"][0]
    name = "VaultTokenV1"
    impl, _ = deploy(rpc, owner, version_from_contract(load(str(EXAMPLES / f"{name}.sol"), name)).code)
    src = tmp_path / "P.sol"
    src.write_text(PROXY)
    init = bytes.fromhex(calldata("initialize(address,uint256)", [owner, 10**24]))
    code = version_from_contract(load(str(src), "P")).code + encode(["address", "bytes"], [impl, init]).hex()
    proxy, block = deploy(rpc, owner, code)

    g = inspect(rpc, proxy)
    assert g.kind == "single account" and g.path[0].lower() == owner.lower()

    from bdp import holders
    assert holders.find(31337, proxy, block, url) == [owner.lower()]
    assert holders.everyone(31337, proxy, block, url) is None      # this token emits no Transfer events
    monkeypatch.setenv("BDP_RPC_URL", url)
    out = tmp_path / "r.html"
    cli.main(["check", str(EXAMPLES / f"{name}.sol:{name}"),
              str(EXAMPLES / "VaultTokenV2Unsafe.sol:VaultTokenV2Unsafe"), "--proxy", proxy,
              "--block", str(block), "--runs", "16", "--out", str(out)])
    d = json.loads(out.with_suffix(".json").read_text())
    broken = {r["rule"] for r in d["rules"] if r["verdict"] == "broken by upgrade"}
    assert broken == {"initializer_cannot_run_again", "transfer_conserves_tokens",
                      "outsider_cannot_take_ownership", "outsider_cannot_mint"}
    assert d["governance"]["kind"] == "single account"
