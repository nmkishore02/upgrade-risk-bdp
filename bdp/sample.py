"""Sample real upgrades at random from public endpoints. No API key is needed.

Picks random block windows, reads every Upgraded(address) event in them, looks up the
implementation just before each event, and keeps upgrades whose old and new code are both
verified on Sourcify. Safe to stop and rerun: finished windows are remembered.
"""
from __future__ import annotations

import itertools
import json
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

from .collect import UPGRADED, write_rows
from .rules import IMPL_SLOT

LOGS = ["https://rpc.mevblocker.io"]
ARCHIVES = {1: "https://eth-mainnet.public.blastapi.io",            # allow batched historical reads
            10: "https://optimism-mainnet.public.blastapi.io",
            56: "https://bsc-mainnet.public.blastapi.io",
            137: "https://polygon-mainnet.public.blastapi.io",
            42161: "https://arbitrum-one.public.blastapi.io"}
ARCHIVE = ARCHIVES[1]
# Fork tests make many small reads, so they use other nodes than the batched lookups above.
FORKS = {1: ["https://rpc.sentio.xyz/mainnet", "https://mainnet.gateway.tenderly.co", ARCHIVE]}
SOURCIFY = "https://sourcify.dev/server/v2/contract"
WINDOW = 5_000
PER_WINDOW = 60          # so one mass deployment cannot dominate the sample
_local = threading.local()


def _session():
    if not hasattr(_local, "s"):
        _local.s = requests.Session()
    return _local.s


def rpc(urls: list[str], method: str, *params, tries=6):
    """Rotate over endpoints with backoff; raise if none answers."""
    start, last = random.randrange(len(urls)), ""
    for i in range(tries):
        try:
            r = _session().post(urls[(start + i) % len(urls)], timeout=30, json={
                "jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            body = r.json()
            if body.get("result") is not None:
                return body["result"]
            last = str(body.get("error"))[:120]
        except (requests.RequestException, ValueError) as e:
            last = type(e).__name__
        time.sleep(min(8, 1.5 ** i))
    raise RuntimeError(f"{method}: {last}")


def call_at(url: str, to: str, data: str, block: int, tries=6) -> str:
    """eth_call at a past block. '' when the contract reverts or has no code; raises if the node never answers."""
    last = ""
    for i in range(tries):
        try:
            body = _session().post(url, timeout=30, json={"jsonrpc": "2.0", "id": 1, "method": "eth_call",
                                                          "params": [{"to": to, "data": data}, hex(block)]}).json()
            if "result" in body:
                return body["result"] if len(body["result"] or "") > 2 else ""
            last = str(body.get("error"))
            if "revert" in last or "invalid opcode" in last or "out of gas" in last or "invalid jump" in last:
                return ""
        except (requests.RequestException, ValueError) as e:
            last = type(e).__name__
        time.sleep(min(8, 1.5 ** i))
    raise RuntimeError(f"eth_call: {last[:120]}")


def calls_at(url: str, calls: list[tuple[str, str]], block: int, tries=4) -> list[str | None]:
    """Many eth_calls in small batches, each answered as in `call_at`. None where the node never answered."""
    out: list = [None] * len(calls)
    for i in range(tries):
        todo = [n for n in range(len(calls)) if out[n] is None]
        if not todo:
            break
        time.sleep(1.5 * i)
        for part in (todo[k:k + 20] for k in range(0, len(todo), 20)):
            try:
                body = _session().post(url, timeout=15, json=[
                    {"jsonrpc": "2.0", "id": n, "method": "eth_call",
                     "params": [{"to": calls[n][0], "data": calls[n][1]}, hex(block)]} for n in part]).json()
            except (requests.RequestException, ValueError):
                continue
            for x in body if isinstance(body, list) else []:
                if x.get("result") is not None:
                    out[x["id"]] = x["result"] if len(x["result"]) > 2 else ""
                elif any(w in str(x.get("error")) for w in ("revert", "invalid opcode", "out of gas", "invalid jump")):
                    out[x["id"]] = ""
    if calls and all(v is None for v in out):
        raise RuntimeError("eth_call: the node did not answer")
    return out


def implementations_at(points: list[tuple[str, int]], url=ARCHIVE, tries=6) -> list[str | None]:
    """Implementation of each proxy at the end of the given block.

    '' means there was none, None means the endpoint never answered for that one.
    """
    out: list = [None] * len(points)
    todo = list(range(len(points)))
    for attempt in range(tries):
        try:
            body = _session().post(url, timeout=30, json=[
                {"jsonrpc": "2.0", "id": i, "method": "eth_getStorageAt",
                 "params": [points[i][0], IMPL_SLOT, hex(points[i][1])]} for i in todo]).json()
            for x in body if isinstance(body, list) else []:
                word = x.get("result")
                if word:
                    out[x["id"]] = "0x" + word[-40:] if int(word, 16) else ""
        except (requests.RequestException, ValueError):
            pass
        todo = [i for i in todo if out[i] is None]
        if not todo:
            break
        time.sleep(min(8, 1.5 ** attempt))
    return out


def history(proxy: str, first: int, last: int, url=ARCHIVE) -> list[tuple[int, str]]:
    """(block, implementation) for each change of the implementation slot, by repeated splitting.

    A change that is undone between two probes can be missed; with 40 probes per round that
    takes a very short-lived implementation.
    """
    out, ranges = [], [(first, last)]
    while ranges:
        lo, hi = ranges.pop()
        step = max(1, (hi - lo) // 40)
        points = sorted({*range(lo, hi, step), hi})
        seen = implementations_at([(proxy, b) for b in points], url)
        if None in seen:
            raise RuntimeError(f"no historical state for {proxy} between {lo} and {hi}")
        for a, b, x, y in zip(points, points[1:], seen, seen[1:]):
            if x != y:
                if b - a == 1:
                    out.append((b, y))
                else:
                    ranges.append((a, b))
    return sorted(out)


class Sources:
    """Name and compiler version of verified contracts, cached."""

    def __init__(self, chain_id=1):
        self.chain_id, self._cache = chain_id, {}

    def get(self, address: str) -> tuple[str, str] | None:
        if address not in self._cache:
            self._cache[address] = self._fetch(address)
        return self._cache[address]

    def _fetch(self, address):
        for i in range(5):
            try:
                r = _session().get(f"{SOURCIFY}/{self.chain_id}/{address}", timeout=30, params={
                    "fields": "compilation.name,compilation.compilerVersion,compilation.language"})
                if r.status_code == 404:
                    return None
                if r.status_code == 200:
                    c = r.json()["compilation"]
                    return (c["name"], c["compilerVersion"].split("+")[0].lstrip("v")) \
                        if c.get("language") == "Solidity" else None
            except (requests.RequestException, ValueError, KeyError):
                pass
            time.sleep(1.5 ** i)
        raise RuntimeError(f"Sourcify did not answer for {address}")


FIELDS = "sources,compilation.compilerVersion,compilation.compilerSettings,compilation.name,proxyResolution"


def source(chain_id, address: str) -> dict:
    """Verified source from Sourcify, kept in .cache/sources so reruns need no network."""
    f = Path(".cache/sources") / f"{chain_id}-{address.lower()}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf8"))
    for i in range(5):
        try:
            r = _session().get(f"{SOURCIFY}/{chain_id}/{address}", params={"fields": FIELDS}, timeout=60)
            if r.status_code == 200:
                data = r.json()
                f.parent.mkdir(parents=True, exist_ok=True)
                tmp = f.with_suffix(f".{threading.get_ident()}.tmp")
                tmp.write_text(json.dumps(data), encoding="utf8")
                tmp.replace(f)
                return data
            if r.status_code == 404:
                break
        except (requests.RequestException, ValueError):
            pass
        time.sleep(1.5 ** i)
    raise RuntimeError(f"no verified source for {address}")


def use_cached_sources():
    """Make Slither's Sourcify loader read through the cache."""
    from crytic_compile.platform import sourcify


    def fetch(chain_id, address):
        data = source(chain_id, address)     # Hardhat 3 names like "project:/a.sol" are illegal on Windows
        return data | {"sources": {k.replace(":", "_"): v for k, v in data["sources"].items()}}
    sourcify._fetch_sourcify_data = fetch


def row(chain_id, proxy, block, tx, old, new, sources, label="", source=""):
    a, b = sources.get(old), sources.get(new)
    return {"chain_id": chain_id, "proxy": proxy, "block": block, "timestamp": "", "tx": tx,
            "old_impl": old, "new_impl": new, "old_name": a[0] if a else "", "new_name": b[0] if b else "",
            "old_solc": a[1] if a else "", "new_solc": b[1] if b else "",
            "verified": int(bool(a and b)), "label": label, "source": source}


def sample(out: str, target: int, seed=1, first=13_000_000, workers=6, budget=540):
    state = Path(out).with_suffix(".progress.json")
    st = json.loads(state.read_text()) if state.exists() else {
        "top": int(rpc(LOGS, "eth_blockNumber"), 16) - 100, "windows": 0, "events": 0,
        "upgrades": 0, "kept": 0, "pairs": [], "errors": 0}
    rnd = random.Random(seed)
    starts = (rnd.randrange(first, st["top"] - WINDOW) for _ in itertools.count())
    for _ in range(st["windows"]):
        next(starts)
    pairs, sources, stop = set(map(tuple, st["pairs"])), Sources(), time.monotonic() + budget

    def window(b):
        logs = rpc(LOGS, "eth_getLogs", {"fromBlock": hex(b), "toBlock": hex(b + WINDOW - 1),
                                         "topics": [UPGRADED]})
        logs = [x for x in logs if len(x["topics"]) > 1]
        return random.Random(b).sample(logs, min(PER_WINDOW, len(logs)))

    with ThreadPoolExecutor(workers) as ex:
        while st["kept"] < target and time.monotonic() < stop:
            batch = [next(starts) for _ in range(workers)]
            found = []
            for f in as_completed([ex.submit(window, b) for b in batch]):
                try:
                    found += f.result()
                except RuntimeError:
                    st["errors"] += 1
            st["events"] += len(found)
            fresh = []
            points = [(x["address"], int(x["blockNumber"], 16) - 1) for x in found]
            chunks = [points[i:i + 50] for i in range(0, len(points), 50)]
            olds = [o for chunk in map(implementations_at, chunks) for o in chunk]
            for log, old in zip(found, olds):
                if old is None:
                    st["errors"] += 1
                    continue
                u = (log["address"], int(log["blockNumber"], 16), log["transactionHash"], old,
                     "0x" + log["topics"][1][-40:])
                if u[3] and u[3] != u[4]:
                    st["upgrades"] += 1
                    if (u[3], u[4]) not in pairs:
                        pairs.add((u[3], u[4]))
                        fresh.append(u)
            rows = []
            for f in as_completed([ex.submit(row, 1, *u, sources, "0", "random sample, assumed safe")
                                   for u in fresh]):
                try:
                    r = f.result()
                    if r["verified"]:
                        rows.append(r)
                except RuntimeError:
                    st["errors"] += 1
            st["kept"] += write_rows(out, sorted(rows, key=lambda r: r["block"]))
            st["windows"] += len(batch)
            st["pairs"] = sorted(pairs)
            state.write_text(json.dumps(st))
            print({k: v for k, v in st.items() if k != "pairs"}, flush=True)
    return st
