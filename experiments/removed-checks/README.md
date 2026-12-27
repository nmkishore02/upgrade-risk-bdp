# Experiment: a signal for removed safety checks

Not part of the released tool. Kept as a record of what was tried after the evaluation.

## Idea

The released permission comparison reads who may call each function. Three missed incidents lost a check on an argument or on the contract's state instead. The experiment records every condition that can make a call revert, and reports a function that anyone can call when it loses more such conditions than it gains.

`code.patch` holds the change (apply it to the released code with `git apply`). It also stops counting a token payment, or an answer from a contract the caller picks, as an access restriction.

## Result

All 331 upgrades were profiled again. The rule was fixed before its results were seen and was not adjusted afterwards.

| Released method | Released tool | With the new signal |
|---|---|---|
| Incidents detected | 10 of 18 | 9 of 18 |
| False alarm rate | 26.3% | 25.9% |
| ROC AUC | 0.673 | 0.707 |

- TokenHolder rose from 24 to 55 and Aztec Connect from 21 to 38, both for the flaw that was exploited. Aztec stays below the alert level.
- zkLink Nova fell from 52 to 49, which is why one fewer incident is detected.
- Astrid is still missed: its upgrade removed one check and added two unrelated ones.
- The signal is present in 2 of 21 unsafe upgrades and 19 of 294 assumed-safe ones, so it is weak evidence on its own.

## Why it was not adopted

The ranking improves and the alert count does not, and both differences are within the margin of error. The change was also designed after the incidents were known, so its results are not a blind test. The released tool therefore stays as evaluated.

Files: `comparison.md`, `ethereum_only.md`, `incidents.md` and `evaluation.json` are the results with the signal; `features.csv` and `features_unsafe.csv` are the profiles they were computed from.
