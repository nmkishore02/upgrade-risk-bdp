# Upgrade risk: VaultTokenV1 to VaultTokenV2Safe

**17/100, low risk**

The score ranks upgrades by risk; it is not the probability of an attack. Its weights start from expert judgement, and the few known incidents barely changed them.

## Why

| Reason | Effect on score |
|---|---|
| New powers for privileged accounts | raises (+0.34) |

## Permission changes

| Severity | Where | Before | After | What changed |
|---|---|---|---|---|
| low | `setCap(uint256)` | - | owner | New privileged function |

## Rule checks

| Rule | Result | Detail |
|---|---|---|
| The owner and proxy admin stay the same through the upgrade | holds |  |
| An outsider cannot run an initializer on the live proxy | holds |  |
| No call sequence by an outsider pushes known balances above total supply | holds |  |
| No call sequence by an outsider changes the implementation or proxy admin | holds |  |
| No call sequence by an outsider raises total supply | holds |  |
| No call sequence by an outsider changes the owner | holds |  |
| Total supply is at least the sum of all known balances | holds |  |
| Total supply equals the sum of all balances | holds |  |
| Total supply and the holder's balance stay the same through the upgrade | holds |  |
| A transfer (including to oneself) neither creates nor destroys tokens | holds |  |
| Every existing state variable keeps its storage slot and type | holds |  |

## Who controls upgrades

Not checked
