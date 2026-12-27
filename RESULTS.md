# Results

## Summary

- On 18 incidents, the framework and the Slither baseline perform about the same. The framework ranks slightly better (ROC AUC 0.67 against 0.62) and raises fewer false alarms (26% against 32%), but the difference is within the margin of error.
- In a blind test on 11 incidents found after the first model was finished, that model caught 5 and Slither caught 7. Slither raised more false alarms (32% against 24%).
- **Learning weights from scratch still fails** (AUC 0.45, worse than chance), even with 21 unsafe upgrades. The released model starts from expert weights.
- The two tools catch different things. The framework alone caught DEI's removed access check. Slither alone caught Gym Network and Penpie.
- Precision is low for every system (at most 14%). The tool helps decide what to review first; it cannot decide on its own that an upgrade is unsafe.

An earlier version of this file, based on 7 incidents, reported a clear advantage over Slither (AUC 0.77 against 0.54). The larger dataset did not confirm it.

## Dataset

| | Upgrades |
|---|---|
| Collected | 331 |
| Known unsafe, confirmed on chain | 21, from 18 incidents |
| Assumed safe, used | 293 |
| Skipped | 14: 12 could not be compiled or tested, 2 repeated a proxy and transaction |
| Dropped | 3: ordinary upgrades of proxies that had an incident |

**"Safe" means no incident is known.** Nobody audited these upgrades, and some may have undiscovered flaws.

The ordinary upgrades are a random sample from Ethereum, blocks 13.0 to 26.5 million. The incidents come from two sources:

- **First set (7 incidents, 10 upgrades):** from the 37 incidents in arXiv:2508.02145.
- **Second set (11 incidents, 11 upgrades):** every exploit in DeFiHackLabs on Ethereum, BNB Chain and Arbitrum (805 with a usable block) was searched for victims that were upgraded proxies. An upgrade was labelled only when its source diff shows that it created the exploited flaw. The labels were committed before the tool was run on them (`data/incident_upgrades.txt` lists the reasoning and the 21 candidates left out).

Thirty candidate upgrades were confirmed on chain; 21 have verified source for both versions.

## Blind test

The first released model (commit `f79921b`, `data/model_first.json`) was run unchanged on the second set and on the same ordinary upgrades.

| System | Precision | Recall | F1 | False positive rate | Incidents detected | ROC AUC |
|---|---|---|---|---|---|---|
| Framework, first released model, unchanged | 0.068 | 0.455 | 0.118 | 0.235 | 5 of 11 | 0.645 |
| Slither version difference (baseline) | 0.069 | 0.636 | 0.125 | 0.321 | 7 of 11 | 0.705 |

This is the fairest comparison in this file, because nothing in the tool could have been fitted to these incidents. One caveat: the ordinary upgrades are the same ones the first model was trained on.

## Cross-validation on all incidents

Five-fold cross-validation, repeated ten times. All upgrades of a proxy stay in the same fold, and so do three presale contracts that share a vendor's code. Alerts are raised at a score of 50. The baseline alerts on any new High or Medium Slither finding.

| System | Precision | Recall | F1 | False positive rate | Incidents detected | ROC AUC | Average precision |
|---|---|---|---|---|---|---|---|
| Framework, learned from scratch (planned) | 0.079 | 0.238 | 0.119 | 0.198 | 5 of 18 | 0.449 | 0.074 |
| Framework, learned from data with signal directions fixed (added later) | 0.095 | 0.286 | 0.143 | 0.195 | 6 of 18 | 0.566 | 0.102 |
| Framework, learned from expert weights (added later) | 0.115 | 0.476 | 0.185 | 0.263 | 10 of 18 | 0.673 | 0.197 |
| Framework, expert weights only | 0.143 | 0.429 | 0.214 | 0.184 | 7 of 18 | 0.731 | 0.160 |
| Slither version difference (baseline) | 0.105 | 0.524 | 0.175 | 0.321 | 11 of 18 | 0.625 | 0.123 |

95% intervals, resampling whole proxies:

| System | ROC AUC | AUC gain over the baseline |
|---|---|---|
| Learned from scratch | 0.29 to 0.60 | -0.33 to -0.05 |
| Learned from data, signal directions fixed | 0.40 to 0.71 | -0.23 to +0.09 |
| Learned from expert weights | 0.53 to 0.79 | -0.07 to +0.17 |
| Expert weights only | 0.60 to 0.83 | -0.02 to +0.25 |

Ten of 18 incidents means a detection rate anywhere from 34% to 75%.

![ROC](results/roc_curve.png)
![Precision and recall](results/pr_curve.png)

## Ethereum only

The project document's scope is Ethereum. These are the same out-of-fold scores, counted on Ethereum upgrades only (13 unsafe, 293 assumed safe).

| System | Precision | Recall | F1 | False positive rate | Incidents detected | ROC AUC |
|---|---|---|---|---|---|---|
| Framework, learned from scratch (planned) | 0.065 | 0.308 | 0.107 | 0.198 | 4 of 13 | 0.444 |
| Framework, learned from data with signal directions fixed | 0.066 | 0.308 | 0.108 | 0.195 | 4 of 13 | 0.594 |
| Framework, learned from expert weights (released) | 0.083 | 0.538 | 0.144 | 0.263 | 7 of 13 | 0.685 |
| Framework, expert weights only | 0.100 | 0.462 | 0.164 | 0.184 | 6 of 13 | 0.743 |
| Slither version difference (baseline) | 0.078 | 0.615 | 0.139 | 0.321 | 8 of 13 | 0.680 |

## How to read these numbers

- **Learned from scratch** is the method in the original plan. It fails because the incidents have little in common: no single signal appears in more than 13 of the 21 unsafe upgrades, and that one (a new privileged function) appears in half of the safe upgrades too.
- **Learned from data with signal directions fixed** was added later as a second attempt to learn from the data alone. The model is told only that a timelock may lower the score and every other signal may raise it. It is better than the first attempt (AUC 0.57 against 0.45) and still below the baseline.
- **Learned from expert weights** was added after seeing that failure. The data now moves the weights a little: validation chose a medium pull towards the expert weights in 29 of 50 folds. This is the released model (`data/model.json`).
- **Expert weights** were never fitted to labels, but some checks were corrected while the first 7 incidents were being studied. The blind test is free of that problem.
- **The score is not a calibrated probability.**

![Weights by method](results/weights_by_method.png)

## What each signal adds

| Weights | Signals used | Recall | False positive rate | ROC AUC |
|---|---|---|---|---|
| Learned from scratch | All | 0.238 | 0.198 | 0.449 |
| Learned from scratch | Without rules | 0.238 | 0.201 | 0.474 |
| Learned from scratch | Without governance | 0.238 | 0.218 | 0.489 |
| Learned from scratch | Without permissions | 0.095 | 0.150 | 0.315 |
| Expert | All | 0.429 | 0.184 | 0.731 |
| Expert | Without rules | 0.429 | 0.154 | 0.721 |
| Expert | Without governance | 0.429 | 0.140 | 0.728 |
| Expert | Without permissions | 0.000 | 0.000 | 0.488 |

Permission changes carry the signal: without them nothing is detected. Rule checks and governance add almost nothing on this dataset. Governance adds false alarms, because one key controls more than half of the ordinary upgrades.

![Feature importance](results/feature_importance.png)

## Rule checks on the dataset

Every rule in the plan ran on real chain state before and after each upgrade. For the 86 upgrades of token contracts, holders were found automatically and the supply rules were included.

| Rule | Broken by an upgrade |
|---|---|
| Storage layout preserved | 15 (1 unsafe: EFVault) |
| Initializer cannot run again | 5 |
| Total supply unchanged by the upgrade | 2 |
| Admin and owner unchanged by the upgrade | 1 (unsafe: Ronin) |
| Total supply equals the sum of all balances | 0 |
| Total supply covers all known balances | 0 |
| Outsider cannot mint, take ownership, change the code or break the supply | 0 |

**Total supply equals the sum of all balances** needs every holder. The tool reads the token's whole Transfer history from Etherscan, lists every account that ever received tokens, and adds up their balances on the forked chain.

- It ran on 44 of the 86 token upgrades. No upgrade broke it.
- On 3 tokens the sum already differed from the supply before the upgrade, so the upgrade is not blamed.
- The other 42 tokens have more than 3,000 addresses in their history, more than 250 holders, or are on BNB Chain, which the free Etherscan plan does not serve. They get the weaker rule: known balances never exceed the supply.

## Checks against Etherscan and Alchemy

- **Etherscan.** `python -m bdp crosscheck` looks up each proxy's upgrade history on Etherscan. All 328 dataset upgrades on Ethereum and Arbitrum are in it, with the same block and implementation (`data/etherscan_check.csv`). The 12 upgrades on BNB Chain could not be checked with a free key.
- **Alchemy.** Ten dataset upgrades were tested again through an Alchemy archive node and gave the same rule verdicts as the public nodes. Two live reports through Alchemy gave the same scores (DEI 82, Kelp 13). The key covered Ethereum only; other chains used the public nodes.

## Incidents one by one

Scores are from folds where the incident was held out.

| Incident | Chain | Score, released method | Score, learned from scratch | Blind-test score | Slither baseline |
|---|---|---|---|---|---|
| EFVault | 1 | 29 | 7 | in first set | nothing |
| Ronin Bridge | 1 | 97 | 56 | in first set | alert |
| Floor Protocol | 1 | 97 | 33 | in first set | alert |
| Bedrock uniBTC | 1 | 100 | 87 | in first set | alert |
| DEI | 42161 | 66 | 45 | in first set | nothing |
| DEI | 1 | 47 | 36 | in first set | nothing |
| DEI | 56 | 47 | 36 | in first set | nothing |
| SafeMoon | 56 | 31 | 33 | in first set | nothing |
| SafeMoon | 56 | 27 | 32 | in first set | nothing |
| Level Finance | 56 | 53 | 32 | in first set | alert |
| BTC20 | 1 | 59 | 39 | 54 | alert |
| zkLink Nova | 1 | 52 | 32 | 52 | alert |
| Aztec Connect | 1 | 21 | 29 | 16 | nothing |
| Gym Network | 56 | 33 | 38 | 26 | alert |
| Schnoodle | 1 | 86 | 55 | 88 | alert |
| Penpie | 1 | 35 | 26 | 34 | alert |
| Qubit | 1 | 21 | 29 | 16 | nothing |
| Astrid | 1 | 18 | 29 | 14 | nothing |
| Presale | 1 | 100 | 78 | 100 | alert |
| WSM | 56 | 96 | 65 | 97 | alert |
| TokenHolder | 56 | 24 | 31 | 16 | nothing |

- **Caught through the real flaw:** DEI (`burnFrom` lost its access check), Presale (`buyWithEth` lost its whitelist), EFVault (storage slots shifted, found but scored below the alert level).
- **Missed, and why:** Aztec's access check sat inside an if-else, which the permission comparison does not read. Astrid, TokenHolder and Qubit lost checks on function *arguments*, not on the caller. SafeMoon's and Gym Network's flaws were ordinary logic errors.
- For the other alerts, we did not verify that the flagged function is the exploited one.

![Scores by label](results/score_distribution.png)

## Experiment after the evaluation: removed safety checks

After the evaluation, one more permission signal was tried: a function anyone can call that loses conditions which could make it revert. It found the exploited flaw in TokenHolder (score 24 to 55) and Aztec Connect (21 to 38), and raised ROC AUC from 0.673 to 0.707. It detected 9 of 18 incidents instead of 10, because zkLink Nova fell just below the alert level, and it is also present in 19 of 294 assumed-safe upgrades.

It was not adopted. The differences are within the margin of error, and the signal was designed after the incidents were known. The code change and its full results are in `experiments/removed-checks/`.

## Known issues

- 26 ordinary upgrades score above 90. We have not reviewed them, so they may be false alarms or real weaknesses.
- The five "initializer can be run by an outsider" results are fresh proxies replacing an `EmptyContract`. They were open at that block, probably only until the team initialised them.
- The two "supply changed" results may be tokens whose supply changes in the same block for other reasons.

## Sample reports

- Unsafe, caught: [DEI](reports/unsafe-dei.md), [Presale](reports/unsafe-presale.md) (blind test)
- Unsafe, flaw found but below the threshold: [EFVault](reports/unsafe-efvault.md)
- Assumed safe: [KelpEarnedPoint](reports/safe-kelp.md)
