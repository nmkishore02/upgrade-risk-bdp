"""Who controls the upgrade? Read the proxy's admin from chain and classify it."""
from __future__ import annotations

import itertools
import time
from dataclasses import dataclass, field

import requests
from eth_utils import keccak, to_checksum_address

ADMIN_SLOT = "0xb53127684a568b3173ae13b9f8a6016e243e63b6e8ee1178d6a717850b5d6103"
ZERO = "0x" + "0" * 40


class Rpc:
    def __init__(self, url: str | list[str], block: int | str = "latest", tries: int = 6):
        """`url` may be several nodes: a node that is rate limited or down hands over to the next one."""
        self._tries, self._s = tries, requests.Session()      # reuse the connection
        self._urls, self._ids = [url] if isinstance(url, str) else list(url), itertools.count(1)
        self.block = hex(block) if isinstance(block, int) else block

    def request(self, method, *params):
        """Errors never include the URL, which usually embeds an API key."""
        for attempt in range(self._tries):
            try:
                r = self._s.post(self._urls[0], timeout=30, json={
                    "jsonrpc": "2.0", "id": next(self._ids), "method": method, "params": params})
                body = r.json()
                limited = r.status_code == 429 or "rate limit" in str(body.get("error")).lower()
                if not limited and r.status_code < 500 and ("result" in body or "error" in body):
                    return body
                problem = "rate limited" if limited else f"HTTP {r.status_code}"
            except (requests.RequestException, ValueError) as e:
                problem = type(e).__name__
            self._urls.append(self._urls.pop(0))              # stay on a node that works, leave one that does not
            if attempt + 1 < self._tries and len(self._urls) == 1:
                time.sleep(1.7 ** attempt)
            elif attempt + 1 < self._tries:
                time.sleep(0.5 * (attempt // len(self._urls)))
        raise RuntimeError(f"RPC {method} failed: {problem}")

    def _state(self, method, *params) -> str:
        body = self.request(method, *params, self.block)
        if "error" in body:
            raise RuntimeError(f"RPC {method}: {body['error'].get('message')}")
        return body["result"]

    def code(self, a): return self._state("eth_getCode", a)
    def storage(self, a, slot): return self._state("eth_getStorageAt", a, slot)

    def call(self, to, sig) -> bytes | None:
        """None if the call reverts or returns nothing; other failures are raised."""
        body = self.request("eth_call", {"to": to, "data": "0x" + keccak(text=sig)[:4].hex()}, self.block)
        if "error" in body:
            err = body["error"]
            if err.get("code") == 3 or "revert" in str(err.get("message")).lower() \
                    or "invalid opcode" in str(err.get("message")).lower():
                return None
            raise RuntimeError(f"RPC eth_call: {err.get('message')}")
        raw = bytes.fromhex(body["result"][2:])
        return raw if len(raw) >= 32 else None


@dataclass
class Governance:
    kind: str = "unknown"            # single account | multisig | timelock | dao | contract | none | unknown
    threshold: int = 0
    signers: int = 0
    delay_seconds: int = 0
    path: list = field(default_factory=list)

    def describe(self) -> str:
        delay = f"{self.delay_seconds / 3600:g} h delay"
        return {
            "single account": "A single account can upgrade" + (f" after a {delay}" if self.delay_seconds else " alone, at once"),
            "multisig": f"{self.threshold}-of-{self.signers} multisig" + (f" with a {delay}" if self.delay_seconds else ""),
            "timelock": f"Timelock with a {delay}",
            "dao": "On-chain governance vote" + (f" with a {delay}" if self.delay_seconds else ""),
            "contract": "A contract whose rules could not be identified",
            "none": "No admin is set",
        }.get(self.kind, "Not checked")


def _address(word) -> str:
    raw = bytes.fromhex(word[2:]) if isinstance(word, str) else word
    return to_checksum_address(raw[-20:]) if raw else ZERO


def inspect(rpc: Rpc, proxy: str) -> Governance:
    admin = _address(rpc.storage(proxy, ADMIN_SLOT))
    if admin == ZERO:                                  # UUPS: the proxy's own owner decides
        got = rpc.call(proxy, "owner()")
        if got is None:                                # e.g. role based: not resolvable here
            return Governance("unknown")
        admin = _address(got)
        if admin == ZERO:
            return Governance("none")
    return classify(rpc, admin)


def inspect_upgrade(rpc: Rpc, proxy: str, tx_hash: str) -> Governance:
    """Governance of a past upgrade. Falls back to who really sent it when the contract
    does not reveal an owner, for example because it uses roles."""
    g = inspect(rpc, proxy)
    if g.kind not in ("unknown", "contract", "none"):
        return g
    tx = rpc.request("eth_getTransactionByHash", tx_hash).get("result")
    if not tx or not tx.get("to"):
        return g
    ours = {proxy.lower(), *(p.lower() for p in g.path)}
    sent = classify(rpc, tx["from"] if tx["to"].lower() in ours else tx["to"])
    return g if sent.kind == "contract" and g.kind != "unknown" else sent


def classify(rpc: Rpc, admin: str) -> Governance:
    """Follow the chain of owners from `admin` to an account, multisig or timelock."""
    g = Governance(path=[admin])
    for _ in range(5):
        code = rpc.code(admin)
        if code in ("0x", "") or code.startswith("0xef0100"):    # plain or EIP-7702 account
            g.kind = "single account"
            return g
        threshold = rpc.call(admin, "getThreshold()")
        owners = rpc.call(admin, "getOwners()")
        if threshold and owners and len(owners) >= 64:
            g.threshold, g.signers = int.from_bytes(threshold[:32], "big"), int.from_bytes(owners[32:64], "big")
            # a 1-of-n Safe is as weak as one key
            g.kind = "multisig" if g.threshold > 1 else "single account"
            return g
        if rpc.call(admin, "votingPeriod()"):            # OpenZeppelin Governor, Compound Bravo
            g.kind = "dao"
            return g
        delay = rpc.call(admin, "getMinDelay()") or rpc.call(admin, "delay()")
        if delay:
            g.kind, g.delay_seconds = "timelock", int.from_bytes(delay[:32], "big")
        nxt = rpc.call(admin, "owner()") or (rpc.call(admin, "admin()") if delay else None)
        nxt = _address(nxt) if nxt else ZERO
        if nxt == ZERO or nxt in g.path:
            break
        admin = nxt
        g.path.append(admin)
    if g.kind == "unknown":
        g.kind = "contract"
    return g
