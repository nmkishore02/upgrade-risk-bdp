# Upgrade risk: DEIStablecoin to DEIStablecoin

**82/100, high risk**

The score ranks upgrades by risk; it is not the probability of an attack. Its weights start from expert judgement, and the few known incidents barely changed them.

Proxy `0xDE1E704dae0B4051e80DAbB26ab6ad6c12262DA0`, chain 1, block 17118515. Dataset label: known unsafe: DEI: https://rekt.news/deus-dao-r3kt.

## Why

| Reason | Effect on score |
|---|---|
| Restrictions removed or one-time functions made repeatable | raises (+2.27) |
| Protected data that anyone can now change | raises (+1.34) |
| Days of upgrade delay | lowers (-0.22) |

## Permission changes

| Severity | Where | Before | After | What changed |
|---|---|---|---|---|
| critical | `burnFrom(address,uint256)` | roles[BURNER_ROLE].hasRole | anyone | Access restriction was removed |
| high | `totalSupply` | restricted | anyone | Now writable by anyone through burn(uint256), burnFrom(address,uint256) |

## Rule checks

| Rule | Result | Detail |
|---|---|---|
| The owner and proxy admin stay the same through the upgrade | holds |  |
| An outsider cannot run an initializer on the live proxy | holds |  |
| No call sequence by an outsider pushes known balances above total supply | holds |  |
| No call sequence by an outsider changes the implementation or proxy admin | holds |  |
| No call sequence by an outsider raises total supply | holds |  |
| Total supply is at least the sum of all known balances | holds |  |
| Total supply equals the sum of all balances | holds |  |
| Total supply and the holder's balance stay the same through the upgrade | holds |  |
| A transfer (including to oneself) neither creates nor destroys tokens | holds |  |
| Every existing state variable keeps its storage slot and type | holds |  |

## Who controls upgrades

Timelock with a 72 h delay
