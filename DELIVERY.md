# Delivery note

## What is in this package

| Item | Where |
|---|---|
| The tool (Python package and command line) | `bdp/` |
| Written report | `docs/Final-Report.docx` |
| Presentation, ten slides with speaker notes | `docs/Presentation.pptx` |
| Project document with updated wording | `docs/Project-Document-Corrected.docx` |
| Measured results, tables and figures | `RESULTS.md`, `results/` |
| Labelled dataset | `data/` |
| Sample one-page risk reports | `reports/`, `examples/` |
| Notebook for a laptop or Google Colab | `notebooks/evaluation.ipynb` |
| Tests (56) | `tests/` |
| Public repository | https://github.com/nmkishore02/upgrade-risk-bdp |

## How to run it

Needs Python 3.10 to 3.14 and Node.js. Setup installs about 750 MB and takes a few minutes.

Windows:

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1
. .\env.ps1
python -m pytest -q
```

Linux, WSL or macOS:

```bash
bash setup.sh
source env.sh
python -m pytest -q
```

`README.md` has the demo and every other command.

## What the results show

- Every component in the project document was built and run on real upgrades.
- On 18 incidents, the tool detects 10 with a 26% false alarm rate. A Slither baseline detects 11 with 32%. The difference is within the margin of error: the tool matches the baseline and does not beat it.
- Weights could not be learned from data alone with this few incidents. The released model starts from expert weights.

## What is not done

- The free Etherscan plan does not serve BNB Chain, so the 12 upgrades there were not confirmed against Etherscan and their tokens get the weaker supply rule.
- The notebook has not been run on Google Colab itself.
- The report and slides carry no author name. Add it before submitting.
