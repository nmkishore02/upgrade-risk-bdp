# Behaviour-Aware Security Verification and Risk Assessment for Upgradeable Smart Contracts

`bdp` (Behavioral Delta Profile) compares the old and new version of an upgradeable contract by *behaviour*: who can call what, which safety rules still hold, whether stored data keeps its place, and who controls the upgrade. It combines these into a 0-100 risk score with plain-language reasons. No LLM is used anywhere in the scoring.

Measured results are in [RESULTS.md](RESULTS.md).

## Architecture

```
 old version ─┐   ┌─ permissions.py   who can call each function, before and after
              ├──►├─ storage.py       does every stored variable keep its slot
 new version ─┘   ├─ rules.py         fuzzed rules on a fork (Foundry)          ──► model.py ──► report.py
 proxy ──────────►└─ governance.py    single key, multisig, timelock or DAO         score        HTML, MD, JSON
                     baseline.py      new Slither findings, for comparison only
```

| File | Role |
|---|---|
| `bdp/sample.py`, `collect.py`, `incidents.py` | Build the dataset: random mainnet upgrades, histories of chosen proxies (Etherscan), confirmed incidents |
| `bdp/holders.py` | Find real token holders, for the supply rules |
| `bdp/model.py`, `plots.py` | Logistic regression, cross-validation, tables and figures |
| `bdp/cli.py` | Command line |

## Setup (Windows)

Needs Python 3.10+ (tested on 3.14) and Node.js. This installs everything into `.venv` and `.tools`:

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1
```

Then, in each new terminal:

```powershell
. .\env.ps1
```

On Linux, WSL or macOS, run `bash setup.sh` once and `source env.sh` in each new terminal. The project was developed on Windows; every push is also tested on Linux and macOS by the GitHub workflow.

## Demo

A local check, no network needed:

```powershell
python -m bdp check examples/VaultTokenV1.sol:VaultTokenV1 examples/VaultTokenV2Unsafe.sol:VaultTokenV2Unsafe --init "initialize(address,uint256)" 0x4444444444444444444444444444444444444444 1000000 --holder 0x4444444444444444444444444444444444444444 --only-holder
```

A one-page report for a real upgrade in the dataset (uses public archive nodes):

```powershell
python -m bdp history 0xab86672eb5335264c4c4b75262630ae1fb8dcf2a68aaafe4bb9fc3232b886712 --out reports/unsafe-efvault.html
```

`check --fail-on 70` exits with code 2 at or above that score, for use in CI.

## Reproduce the evaluation

From the profiles in this repository (seconds, offline):

```powershell
python -m bdp train data/features.csv data/features_unsafe.csv
```

This writes `data/model.json` and everything in `results/`. To rebuild from scratch (hours, needs network):

```powershell
python -m bdp sample --target 300 --minutes 30
python -m bdp incidents
python -m bdp features data/unsafe.csv --out data/features_unsafe.csv
python -m bdp features data/upgrades.csv --workers 5
python -m bdp rules data/unsafe.csv data/upgrades.csv
python -m bdp train data/features.csv data/features_unsafe.csv
```

Every step can be stopped and rerun; finished work is kept. No API key is needed: the defaults are free public nodes and Sourcify. Two keys are optional:

- `ALCHEMY_API_KEY` (or `BDP_RPC_URL` for any other archive node) makes the fork tests much faster.
- `ETHERSCAN_API_KEY` enables `python -m bdp collect proxies.txt`, which reads the upgrade history of chosen proxies from Etherscan.

Put the keys in a `.env` file (copy `.env.example`); it is never committed. Both paths were run for the published results: `python -m bdp crosscheck data/unsafe.csv data/upgrades.csv` confirms the dataset against Etherscan's upgrade histories, Etherscan supplies the transfer history for the exact supply rule, and a sample of the rule checks was repeated through Alchemy. The free Etherscan plan does not serve BNB Chain.

`notebooks/evaluation.ipynb` reproduces the evaluation with pandas on a laptop or in Google Colab ([open it there](https://colab.research.google.com/github/nmkishore02/upgrade-risk-bdp/blob/main/notebooks/evaluation.ipynb)); it was run on both and gives the same numbers. A fresh sample will differ from the published one because new blocks widen the range it draws from, so keep `data/upgrades.csv` to reproduce the numbers.

## Method

1. **Collect.** Random block windows on Ethereum are searched for `Upgraded(address)` events. An event counts as an upgrade if the EIP-1967 slot held a different implementation one block earlier. One upgrade is kept per pair of implementations, so clones cannot dominate. Both versions must be verified on Sourcify.
2. **Label.** Unsafe upgrades come from the incidents in arXiv:2508.02145 (`data/incidents.csv`) and from a search of every exploit in DeFiHackLabs for upgraded proxies. Each was confirmed on chain, and the label was placed on the upgrade that *introduced* the flaw. That is often not the last one before the attack; `data/incident_upgrades.txt` records the reasoning. **Every other upgrade is assumed safe because no incident is known for it.**
3. **Permissions.** Each function's guard is derived from Slither's intermediate representation as a set of principals, so an allow-list, a deny-list and a balance check are told apart. Guards are then compared: removed, widened, narrowed or reassigned.
4. **Rules.** Foundry forks the chain at the block of the upgrade and plays random call sequences from an outsider. For tokens, real holders are found from recent transfers and trading pools, and their balances are compared with the total supply. If any rule fails, all rules are rerun one by one on the state before the upgrade too, so an old problem is not blamed on the new version. A failure caused by the network is an error, never a broken rule.
5. **Governance.** The chain of owners is followed from the proxy admin to an account, multisig, timelock or DAO, at the block before the upgrade.
6. **Score.** Logistic regression with balanced classes, learned from data but pulled towards hand-set expert weights. How strongly is chosen by cross-validation inside the training data. A reason's effect is its weight times its value. The originally planned version, learned from scratch, did worse than chance and is reported next to it in `RESULTS.md`.
7. **Evaluate.** Five-fold cross-validation repeated ten times. All upgrades of one proxy stay in the same fold. A blind test scores incidents found after an earlier model was finished, with that model unchanged.

## Limitations

- **Few unsafe examples.** Only 18 incidents (21 upgrades) could be used. That is too few to learn weights from scratch, so the released weights stay close to expert judgement, and the intervals in `RESULTS.md` are wide.
- **No clear advantage over Slither.** On this dataset the two perform about the same.
- **Only caller restrictions are compared.** A check inside an if-else, or a removed check on a function argument, is not seen.
- **"Safe" is an assumption**, so some false alarms may be real problems nobody has exploited.
- **The score ranks risk; it is not a probability of an attack.** Classes are balanced in training, while real unsafe upgrades are far rarer, and 18 incidents are too few to calibrate probabilities.
- **Verified source is required.** Many attackers deploy unverified code. That is a warning sign in itself, but it is outside what this tool can analyse.
- Unsafe upgrades come from three chains and the safe sample from Ethereum only. On BNB Chain and Arbitrum, holders are guessed from trading pools and the owner, because the free nodes do not serve transfer history.
- Only EIP-1967 proxies. Signature-based authorisation is not modelled, and namespaced (ERC-7201) storage is not part of the layout check.
- "Total supply equals the sum of balances" is tested exactly only where every holder can be listed: it needs an Etherscan key, and a token with at most 3,000 addresses in its history and 250 holders. Other tokens get the weaker rule that known balances never exceed the supply.
- A rule that holds was not broken in the calls tried; it is not proven. Functions taking structs are not fuzzed.

## Documents

- `docs/Final-Report.docx`: the written report.
- `docs/Presentation.pptx`: ten slides with speaker notes.
- `docs/Project-Document-Corrected.docx`: the project document with its wording updated to match what was built; `docs/project-document-revised.md` lists each change.

`experiments/removed-checks/` records a further signal that was tried after the evaluation and not adopted, with its code change and results.

## Related tools

`slither-check-upgradeability` compares two versions for storage and initializer problems. Diffusc (archived) fuzzes two versions against each other on a fork. Neither reports permission changes or who controls the upgrade.

## Licence

MIT, see `LICENSE`. The project is published at https://github.com/nmkishore02/upgrade-risk-bdp.

## Tests

```powershell
python -m pytest
```
