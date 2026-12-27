"""Find real token holders, so the supply rules can be tested on an upgrade nobody described to us.

A contract cannot list its holders. They are read from recent Transfer events where the node allows it
(Ethereum), and otherwise guessed from the places tokens usually sit: trading pools, the owner, the contract.
"""
from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from eth_utils import keccak

from . import sample

TRANSFER = "0x" + keccak(text="Transfer(address,address,uint256)").hex().removeprefix("0x")
ZERO = "0x" + "0" * 40
# (factory with getPair, the tokens most pools are paired with)
POOLS = {
    1: ("0x5c69bee701ef814a2b6a3edd4b1652cb9cc5aa6f", ["0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2",
        "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48", "0xdac17f958d2ee523a2206206994597c13d831ec7"]),
    56: ("0xca143ce32fe78f1f7019d7d551a6402fc5350c73", ["0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c",
         "0x55d398326f99059ff775485246999027b3197955", "0xe9e7cea3dedca5984780bafc599bd69add087d56"]),
    42161: ("0xc35dadb65012ec5796536bd9864ed8773abc74c4", ["0x82af49447d8a07e3bd95bd0d56f35241523fbab1",
            "0xff970a61a04b1ca14834a43f5de4533ebddb5cc8"])}
WINDOW, WINDOWS, MOST = 9_999, 12, 20


def _data(text: str, *args) -> str:
    return "0x" + keccak(text=text).hex().removeprefix("0x")[:8] + "".join(a[2:].lower().rjust(64, "0") for a in args)


def is_token(abi) -> bool:
    names = {f.get("name") for f in abi if f.get("type") == "function"}
    return {"balanceOf", "totalSupply"} <= names


def _from_events(proxy: str, block: int) -> list[str]:
    def window(i):
        end = block - i * (WINDOW + 1)
        return sample.rpc(sample.LOGS, "eth_getLogs", {"address": proxy, "topics": [TRANSFER],
                                                       "fromBlock": hex(end - WINDOW), "toBlock": hex(end)}, tries=4)
    seen: dict[str, None] = {}
    with ThreadPoolExecutor(2) as ex:
        for first in range(0, WINDOWS, 4):
            for logs in ex.map(window, range(first, first + 4)):
                for x in reversed(logs):
                    if len(x["topics"]) > 2:
                        seen.setdefault("0x" + x["topics"][2][-40:])
            if len(seen) >= 2 * MOST:
                break
    return list(seen)[:2 * MOST]


def find(chain: int, proxy: str, block: int, url: str) -> list[str]:
    """Up to MOST addresses with a balance at `block`, largest first. A holder whose balance the node
    does not return is left out, which makes the rules weaker but never wrong; no answer at all raises."""
    factory, partners = POOLS.get(chain, ("", []))
    places = [(proxy, _data("totalSupply()")), (proxy, _data("owner()"))] + [(factory, _data("getPair(address,address)", proxy, q)) for q in partners]
    supply, *found = sample.calls_at(url, places, block)
    if supply is not None and not int(supply[:66] or "0", 16):
        return []                                      # nothing has been issued yet
    guesses = [proxy.lower()] + ["0x" + w[-40:] for w in found if w]
    if chain == 1:
        guesses += _from_events(proxy, block)
    guesses = [g for g in dict.fromkeys(guesses) if g != ZERO]
    words = sample.calls_at(url, [(proxy, _data("balanceOf(address)", g)) for g in guesses], block)
    held = [(int(w[:66], 16), a) for w, a in zip(words, guesses) if w and len(w) >= 66 and int(w[:66], 16)]
    return [a for _, a in sorted(held, key=lambda t: (-t[0], t[1]))[:MOST]]


SPAN, ADDRESSES, EVERYONE = 60, 3000, 250      # windows of history, addresses seen, holders the fork test adds up


def everyone(chain: int, proxy: str, block: int, url: str) -> list[str] | None:
    """`_everyone`, remembered on disk: a block's history never changes, and reading it is slow."""
    note = Path(".cache") / "holders" / f"{chain}-{proxy.lower()}-{block}-{'e' if os.environ.get('ETHERSCAN_API_KEY') else 'n'}.json"
    if note.is_file():
        return json.loads(note.read_text())
    found = _everyone(chain, proxy, block, url)
    if Path(".cache").is_dir():
        note.parent.mkdir(exist_ok=True)
        note.write_text(json.dumps(found))
    return found


def _everyone(chain: int, proxy: str, block: int, url: str) -> list[str] | None:
    """Every account that holds the token just before or at `block`, or None if that cannot be established.

    Read from the token's whole Transfer history, so it needs a node that serves old events (Ethereum by
    default, or the user's own node) and a token whose history and number of holders are small enough.
    """
    logs_from = sample.LOGS if chain == 1 and url in sample.ARCHIVES.values() else [url]
    try:
        if os.environ.get("ETHERSCAN_API_KEY"):   # Etherscan serves a contract's whole history in a few requests
            from .collect import Etherscan
            seen = {}
            for x in Etherscan(os.environ["ETHERSCAN_API_KEY"], chain, per_second=1).logs(proxy, TRANSFER, block, most=20 * ADDRESSES):
                if len(x["topics"]) < 3:
                    return None
                seen.setdefault("0x" + x["topics"][1][-40:])
                seen.setdefault("0x" + x["topics"][2][-40:])
                if len(seen) > ADDRESSES:
                    return None
            return _with_balance(proxy, block, url, [a for a in seen if a != ZERO])
        low, high = 0, block                      # first block at which the proxy has code
        while low < high:
            mid = (low + high) // 2
            if len(sample.rpc([url], "eth_getCode", proxy, hex(mid), tries=4)) > 2:
                high = mid
            else:
                low = mid + 1
        starts = range(low, block + 1, WINDOW + 1)
        if len(starts) > SPAN:
            return None
        window = lambda a: sample.rpc(logs_from, "eth_getLogs", {
            "address": proxy, "topics": [TRANSFER], "fromBlock": hex(a), "toBlock": hex(min(a + WINDOW, block))}, tries=5)
        seen: dict[str, None] = {}
        with ThreadPoolExecutor(2) as ex:
            for logs in ex.map(window, starts):
                for x in logs:
                    if len(x["topics"]) < 3:      # not the token standard's event layout
                        return None
                    seen.setdefault("0x" + x["topics"][1][-40:])
                    seen.setdefault("0x" + x["topics"][2][-40:])
                if len(seen) > ADDRESSES:
                    return None
        return _with_balance(proxy, block, url, [a for a in seen if a != ZERO])
    except RuntimeError:
        return None


def _with_balance(proxy: str, block: int, url: str, people: list[str]) -> list[str] | None:
    ask = [(proxy, _data("balanceOf(address)", a)) for a in people]
    before, after = sample.calls_at(url, ask, block - 1), sample.calls_at(url, ask, block)
    if any(w is None for w in before + after):
        return None                               # one unread balance and the list is no longer complete
    amount = lambda w: int(w[:66], 16) if w and len(w) >= 66 else 0
    held = sorted(((max(amount(b), amount(a)), p) for p, b, a in zip(people, before, after)), key=lambda t: (-t[0], t[1]))
    held = [p for v, p in held if v]
    return held if 0 < len(held) <= EVERYONE else None
