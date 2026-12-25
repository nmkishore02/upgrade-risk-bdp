# Corrections to the project document

The project implements every objective in the document. These passages should be reworded so the text matches what was built and measured. Each entry gives the original wording and a replacement.

## Section 2, Existing systems

**Original:** "Static analyzers such as Slither: scan one version at a time and do not show what the upgrade changed."

**Replace with:** "Static analyzers such as Slither scan one version at a time. Slither's `slither-check-upgradeability` does compare two versions, but only for storage layout and initializer problems. Diffusc fuzzes two versions against each other. None of these reports permission changes or considers who controls the upgrade."

## Section 4, Proposed solution

**Original:** "The results combine into a risk score with reasons, using weights learned from real past upgrades."

**Replace with:** "The results combine into a risk score with reasons. The weights start from expert judgement and are adjusted with real past upgrades. Learning them from data alone was tested and did not work with the 18 incidents available."

**Original:** "total supply equals the sum of balances"

**Replace with:** "total supply covers the balances of all known holders" (a contract cannot list its holders, so exact equality cannot be tested).

## Section 6, Methodology

**Original:** "get upgrade histories of proxy contracts from Etherscan (Ethereum, ...)"

**Replace with:** "sample upgrades at random from Ethereum through public archive nodes, with verified source from Sourcify. Etherscan and Alchemy are supported as optional, faster sources. Unsafe upgrades also come from BNB Chain and Arbitrum."

## Section 7, Technologies

- Etherscan API and Alchemy: supported but optional. The published dataset used free public nodes and Sourcify.
- pandas: used to join the dataset tables and in the notebook.
- Add: matplotlib (figures), Sourcify (verified source).

## Section 8, Expected outcome

**Original:** "A risk score with plain-language reasons, based on real past upgrades."

**Replace with:** "A risk score with plain-language reasons, based on expert weights adjusted with real past upgrades."

**Add the measured result:** "On 314 upgrades (21 unsafe, from 18 incidents), the tool detected 10 of 18 incidents with a 26% false alarm rate. A Slither version-difference baseline detected 11 of 18 with 32%. The difference is within the margin of error."

**Open source:** the code carries an MIT licence and is ready to publish. Publishing it to GitHub is the remaining step.
