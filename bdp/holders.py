"""Find real token holders, so the supply rules can be tested on an upgrade nobody described to us.

A contract cannot list its holders. They are read from recent Transfer events where the node allows it
(Ethereum), and otherwise guessed from the places tokens usually sit: trading pools, the owner, the contract.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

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
