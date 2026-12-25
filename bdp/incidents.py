"""Turn the researched incident list into labelled rows, checking every claim on chain."""
from __future__ import annotations

from pathlib import Path

from . import sample


def confirm(line: str, sources: dict) -> dict:
    """Raises RuntimeError unless the proxy really switched to the flawed code in that block."""
    name, chain, proxy, bad, tx, evidence = line.strip().split("|")
    chain, url = int(chain), sample.ARCHIVES[int(chain)]
    if tx.startswith("block:"):
        block, tx = int(tx[6:]), ""
    else:
        block = int(sample.rpc([url], "eth_getTransactionReceipt", tx)["blockNumber"], 16)
    before, after = sample.implementations_at([(proxy, block - 1), (proxy, block)], url)
    if after != bad.lower() or not before or before == after:
        raise RuntimeError(f"not confirmed on chain: {before} -> {after}")
    return sample.row(chain, proxy, block, tx or f"block:{block}", before, after,
                      sources.setdefault(chain, sample.Sources(chain)), "1", f"{name}: {evidence}")


def confirm_all(path: str) -> tuple[list[dict], list[str]]:
    rows, problems, sources = [], [], {}
    for line in Path(path).read_text(encoding="utf8").splitlines():
        if line and not line.startswith("#"):
            try:
                rows.append(confirm(line, sources))
            except RuntimeError as err:
                problems.append(f"{line.split('|')[0]} ({line.split('|')[1]}): {err}")
    return rows, problems
