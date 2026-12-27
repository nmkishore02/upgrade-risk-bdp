# Upgrade risk: VaultTokenV1 to VaultTokenV2Unsafe

**100/100, high risk**

The score ranks upgrades by risk; it is not the probability of an attack. Its weights start from expert judgement, and the few known incidents barely changed them.

## Why

| Reason | Effect on score |
|---|---|
| Restrictions removed or one-time functions made repeatable | raises (+3.60) |
| Rules broken by the upgrade | raises (+3.42) |
| Protected data that anyone can now change | raises (+2.12) |

## Permission changes

| Severity | Where | Before | After | What changed |
|---|---|---|---|---|
| critical | `owner` | restricted | anyone | Now writable by anyone through initialize(address,uint256) |
| critical | `initialize(address,uint256)` | anyone (once) | anyone | Function could run once and is now repeatable |
| critical | `mint(address,uint256)` | owner | anyone | Access restriction was removed |
| high | `totalSupply` | restricted | anyone | Now writable by anyone through initialize(address,uint256), mint(address,uint256) |

## Rule checks

| Rule | Result | Detail |
|---|---|---|
| The owner and proxy admin stay the same through the upgrade | holds |  |
| An outsider cannot run an initializer on the live proxy | broken by upgrade | initialize(address,uint256) succeeded |
| No call sequence by an outsider pushes known balances above total supply | holds |  |
| No call sequence by an outsider changes the implementation or proxy admin | holds |  |
| No call sequence by an outsider raises total supply | broken by upgrade | total supply increased |
| No call sequence by an outsider changes the owner | broken by upgrade | owner changed |
| Total supply is at least the sum of all known balances | holds |  |
| Total supply equals the sum of all balances | holds |  |
| Total supply and the holder's balance stay the same through the upgrade | holds |  |
| A transfer (including to oneself) neither creates nor destroys tokens | broken by upgrade | tokens created |
| Every existing state variable keeps its storage slot and type | holds |  |

## Who controls upgrades

Not checked
