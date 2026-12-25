# Upgrade risk: KelpEarnedPoint to KelpEarnedPoint

**12/100, low risk**

The score ranks upgrades by risk; it is not the probability of an attack. Its weights start from expert judgement, and the few known incidents barely changed them.

Proxy `0x8e3a59427b1d87db234dd4ff63b25e4bf94672f4`, chain 1, block 20546044. Dataset label: random sample, assumed safe.

## Why

| Reason | Effect on score |
|---|---|
| Days of upgrade delay | lowers (-0.39) |
| New powers for privileged accounts | raises (+0.34) |

## Permission changes

| Severity | Where | Before | After | What changed |
|---|---|---|---|---|
| medium | `setExemptFromPause(address,bool)` | - | roles[DEFAULT_ADMIN_ROLE].hasRole | New privileged function affecting isExemptFromPause |
| info | `transfer(address,uint256)` | anyone | isExemptFromPause | Fewer callers are accepted |

## Rule checks

| Rule | Result | Detail |
|---|---|---|
| The owner and proxy admin stay the same through the upgrade | holds |  |
| An outsider cannot run an initializer on the live proxy | holds |  |
| No call sequence by an outsider changes the implementation or proxy admin | holds |  |
| No call sequence by an outsider raises total supply | holds |  |
| Total supply and the holder's balance stay the same through the upgrade | holds |  |
| Every existing state variable keeps its storage slot and type | holds |  |

## Who controls upgrades

Timelock with a 240 h delay
