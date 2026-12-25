# Upgrade risk: PresaleV3 to PresaleV4

**100/100, high risk**

The score ranks upgrades by risk; it is not the probability of an attack. Its weights start from expert judgement, and the few known incidents barely changed them.

Proxy `0x9a15bb3a8fec8d0d810691bafe36f6e5d42360f7`, chain 1, block 21915649. Dataset label: known unsafe: Presale: DeFiHackLabs 2025-08/PresaleV5_exp.sol.

## Why

| Reason | Effect on score |
|---|---|
| Restrictions removed or one-time functions made repeatable | raises (+4.54) |
| Protected data that anyone can now change | raises (+1.34) |
| One key controls upgrades | raises (+0.76) |
| New powers for privileged accounts | raises (+0.68) |

## Permission changes

| Severity | Where | Before | After | What changed |
|---|---|---|---|---|
| critical | `buyWithEth(uint256,bool)` | isWhitelisted | anyone | Access restriction was removed |
| critical | `buyWithUSDC(uint256,bool)` | isWhitelisted | anyone | Access restriction was removed |
| critical | `buyWithUSDT(uint256,bool)` | isWhitelisted | anyone | Access restriction was removed |
| high | `status` | restricted | anyone | Now writable by anyone through buyWithEth(uint256,bool) |
| low | `setDynamicSaleState(bool,address)` | - | owner | New privileged function |
| low | `setMaxTokensToSell(uint256)` | - | owner | New privileged function |
| low | `setPercent(uint256)` | - | owner | New privileged function |
| low | `changeClaimStart(uint256)` | owner | - | Function was removed |
| low | `changeSaleTimes(uint256,uint256)` | owner | - | Function was removed |
| low | `removeFromWhitelist(address[])` | owner | - | Function was removed |
| low | `removeFromWhitelistForWERT(address[])` | owner | - | Function was removed |
| low | `setClaimWhitelistStatus(bool)` | owner | - | Function was removed |
| low | `setStakeingWhitelistStatus(bool)` | owner | - | Function was removed |
| low | `setUSDCInterface(address)` | owner | - | Function was removed |
| low | `startClaim(uint256,uint256,address,address)` | arg.transferFrom and owner | - | Function was removed |
| low | `whitelistUsers(address[])` | owner | - | Function was removed |
| low | `whitelistUsersForWERT(address[])` | owner | - | Function was removed |

## Rule checks

| Rule | Result | Detail |
|---|---|---|
| The owner and proxy admin stay the same through the upgrade | holds |  |
| No call sequence by an outsider changes the implementation or proxy admin | holds |  |
| No call sequence by an outsider changes the owner | holds |  |
| Every existing state variable keeps its storage slot and type | holds |  |

## Who controls upgrades

A single account can upgrade alone, at once
