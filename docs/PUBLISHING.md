# Publishing the project on GitHub

Publishing makes the code and data public. It needs your own GitHub account, so it is the one step left for you.

## Steps

1. Sign in at github.com and create a new repository. Choose **Public**, and do not add a README, licence or .gitignore (the project has them).
2. Unzip the delivery package, open a terminal in that folder, and run the commands below. Replace `YOUR-NAME` and `YOUR-REPO`.

```powershell
git init -b main
git add -A
git commit -m "Behaviour-aware upgrade risk framework"
git remote add origin https://github.com/nmkishore02/upgrade-risk-bdp.git
git push -u origin main
```

3. On the repository page, open **Actions** and check that the `tests` run passes. This workflow was written for GitHub but has not yet run there; the same steps passed on Ubuntu locally.

## Before you push

- **Your email becomes public** with each commit. To hide it, turn on "Keep my email addresses private" in GitHub's email settings and set `git config user.email` to the `noreply` address GitHub shows there.
- The delivery package starts a fresh history, so earlier commits and their author details are not published.
- No API keys or passwords are stored in the project. `.env` files are ignored by Git.

## After publishing

- Add the repository link to the project document and the report.
- The dataset in `data/` is part of the release: `upgrades.csv`, `unsafe.csv`, `incident_upgrades.txt`, `features*.csv` and `rules.csv`.
