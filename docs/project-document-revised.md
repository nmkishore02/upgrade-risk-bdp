# Corrections to the project document

The project implements every objective in the document. Four passages should be reworded so the text matches what was built and measured. `Project-Document-Corrected.docx` is the original with exactly these changes.

## Section 2, Existing systems

**Original:** "Static analyzers such as Slither: scan one version at a time and do not show what the upgrade changed."

**Replace with:** "Static analyzers such as Slither: scan one version at a time. Slither's upgradeability checker and Diffusc do compare two versions, but only for storage layout, initializer problems or differing behaviour under fuzzing. None of them reports permission changes or considers who controls the upgrade."

## Section 4, Proposed solution

**Original:** "using weights learned from real past upgrades" and "It uses learned weights and no LLM".

**Replace with:** "using expert weights adjusted with real past upgrades" and "It uses transparent weights and no LLM". Learning the weights from the data alone was tested in two ways and did not work with the 18 incidents available.

## Section 6, Methodology

**Original:** "get upgrade histories of proxy contracts from Etherscan (Ethereum, ...)"

**Replace with:** "sample proxy upgrades at random from Ethereum and confirm each against the proxy's upgrade history from Etherscan (...). Unsafe upgrades also come from BNB Chain and Arbitrum."

## Section 8, Expected outcome

**Original:** "A risk score with plain-language reasons, based on real past upgrades."

**Replace with:** "A risk score with plain-language reasons, based on expert weights adjusted with real past upgrades."

**The last line** is replaced by the measured result: "Measured on 314 upgrades (21 unsafe, from 18 incidents): the tool detected 10 of 18 incidents with a 26% false alarm rate; the Slither baseline detected 11 of 18 with 32%. The difference is within the margin of error."

## Unchanged, and now met as written

- "total supply equals the sum of balances": tested exactly on the 44 token upgrades whose full holder list could be read.
- Etherscan API, Alchemy, pandas, Google Colab or own laptop: all used. Sourcify and matplotlib were used in addition.
- Open source: published under the MIT licence at https://github.com/nmkishore02/upgrade-risk-bdp.
