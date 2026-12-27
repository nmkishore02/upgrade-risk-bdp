# Upgrade risk: EFVault to EFVault

**48/100, medium risk**

The score ranks upgrades by risk; it is not the probability of an attack. Its weights start from expert judgement, and the few known incidents barely changed them.

Proxy `0xBDB515028A6fA6CD1634B5A9651184494aBfD336`, chain 1, block 16696143. Dataset label: known unsafe: EFVault: DeFiHackLabs 2023-02/EFVault_exp.sol.

## Why

| Reason | Effect on score |
|---|---|
| Rules broken by the upgrade | raises (+1.47) |
| New powers for privileged accounts | raises (+0.34) |

## Permission changes

| Severity | Where | Before | After | What changed |
|---|---|---|---|---|
| low | `initialize(address,string,string,uint256,address)` | - | anyone (once) | New one-time initializer: run it in the upgrade transaction itself |
| low | `setWhitelist(address)` | - | owner | New privileged function |
| info | `initialize(address,string,string)` | anyone (once) | - | Function was removed |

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
| Every existing state variable keeps its storage slot and type | broken by upgrade | maxDeposit moved from slot 204 to slot 206; paused moved from slot 206 to slot 207 |

## Who controls upgrades

2-of-3 multisig
