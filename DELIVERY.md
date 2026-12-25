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
| Tests (52) | `tests/` |
| Steps to publish on GitHub | `docs/PUBLISHING.md` |

## How to run it

Needs Python 3.10 to 3.14 and Node.js. Setup installs about 750 MB and takes a few minutes.

Windows:

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1
. .\env.ps1
python -m pytest -q
```

Linux or WSL:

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

- The project is not yet on GitHub. Publishing needs the owner's account; the steps are in `docs/PUBLISHING.md`.
- The optional Etherscan and Alchemy paths were not run against the live services. The default path, which needs no keys, produced all published results.
- The report and slides carry no author name. Add it before submitting.
