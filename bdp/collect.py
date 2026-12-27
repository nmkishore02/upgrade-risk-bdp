"""Collect upgrade histories of EIP-1967 proxies from Etherscan (API v2)."""
from __future__ import annotations

import csv
import time
from pathlib import Path

import requests
from eth_utils import keccak

API = "https://api.etherscan.io/v2/api"
UPGRADED = "0x" + keccak(text="Upgraded(address)").hex().removeprefix("0x")
FIELDS = ["chain_id", "proxy", "block", "timestamp", "tx", "old_impl", "new_impl",
          "old_name", "new_name", "old_solc", "new_solc", "verified", "label", "source"]


class Etherscan:
    def __init__(self, key: str, chain_id: int = 1, per_second: float = 3, session=None):
        self._key, self.chain_id, self._gap = key, chain_id, 1 / per_second
        self._s, self._last = session or requests.Session(), 0.0

    def get(self, **params):
        for attempt in range(4):
            time.sleep(max(0, self._last + self._gap - time.monotonic()))
            self._last = time.monotonic()
            try:
                body = self._s.get(API, timeout=30, params=dict(
                    params, chainid=self.chain_id, apikey=self._key)).json()
            except (requests.RequestException, ValueError) as e:     # message would hold the key
                raise RuntimeError(f"Etherscan request failed: {type(e).__name__}") from None
            if body.get("status") == "1" or "No records" in str(body.get("message")):
                return body["result"] or []
            if "rate limit" not in str(body.get("result")).lower():
                break
            time.sleep(2 ** attempt)
        raise RuntimeError(f"Etherscan: {body.get('message')}: {body.get('result')}")

    def logs(self, address: str, topic0: str, upto: int | str = "latest", most: int = 200_000):
        """Every event of one kind from a contract, oldest first. Raises if there are more than `most`."""
        start, seen, count = 0, set(), 0
        while True:
            page = self.get(module="logs", action="getLogs", address=address, topic0=topic0,
                            fromBlock=start, toBlock=upto, page=1, offset=1000)
            fresh = [x for x in page if (x["transactionHash"], x["logIndex"]) not in seen]
            for x in fresh:
                seen.add((x["transactionHash"], x["logIndex"]))
                yield x
            count += len(fresh)
            if count > most:
                raise RuntimeError("Etherscan: too many events")
            if len(page) < 1000:
                return
            last = int(page[-1]["blockNumber"], 16)
            if last == start and not fresh:
                raise RuntimeError("Etherscan: more than 1000 events in one block")
            start = last                           # that block may hold more; repeats are skipped

    def upgrades(self, proxy: str) -> list[dict]:
        out, page = [], 1
        while True:
            logs = self.get(module="logs", action="getLogs", address=proxy, topic0=UPGRADED,
                            fromBlock=0, toBlock="latest", page=page, offset=1000)
            for log in logs:
                if len(log["topics"]) > 1:
                    out.append({"block": int(log["blockNumber"], 16), "tx": log["transactionHash"],
                                "timestamp": int(log["timeStamp"], 16),
                                "impl": "0x" + log["topics"][1][-40:]})
            if len(logs) < 1000:
                return out
            page += 1

    def contract_name(self, address: str) -> str:
        """Empty when the source is not verified."""
        return self.get(module="contract", action="getsourcecode", address=address)[0]["ContractName"]


def collect(api: Etherscan, proxy: str, names: dict | None = None) -> list[dict]:
    """One row per (old, new) implementation pair. The first Upgraded event is the deployment."""
    names = {} if names is None else names
    history = api.upgrades(proxy)
    rows = []
    for a, b in zip(history, history[1:]):
        if a["impl"] == b["impl"]:
            continue
        for x in (a["impl"], b["impl"]):
            if x not in names:
                names[x] = api.contract_name(x)
        old, new = names[a["impl"]], names[b["impl"]]
        rows.append({"chain_id": api.chain_id, "proxy": proxy, "block": b["block"],
                     "timestamp": b["timestamp"], "old_solc": "", "new_solc": "", "tx": b["tx"], "old_impl": a["impl"],
                     "new_impl": b["impl"], "old_name": old, "new_name": new,
                     "verified": int(bool(old and new)), "label": "", "source": ""})
    return rows


def write_rows(path: str, rows: list[dict]):
    """Append new rows, keeping existing ones (and any labels already added by hand)."""
    p = Path(path)
    seen = set()
    if p.exists():
        with p.open(newline="", encoding="utf8") as f:
            seen = {(r["chain_id"], r["tx"], r["proxy"].lower()) for r in csv.DictReader(f)}
    fresh = [r for r in rows if (str(r["chain_id"]), r["tx"], r["proxy"].lower()) not in seen]
    with p.open("a", newline="", encoding="utf8") as f:
        w = csv.DictWriter(f, FIELDS)
        if not seen and p.stat().st_size == 0:
            w.writeheader()
        w.writerows(fresh)
    return len(fresh)
