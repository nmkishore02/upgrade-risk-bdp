#!/usr/bin/env bash
# One-time setup for Linux, WSL and macOS. The Windows equivalent is setup.ps1.
# The environment lives in the home folder: .venv here belongs to Windows, and Python
# imports from /mnt/<drive> are very slow under WSL.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
VENV="${BDP_VENV:-$HOME/.venvs/behaviour-aware-security}"
[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
"$VENV/bin/python" -m pip install -q -r requirements.txt
case "$(uname -s)" in Linux) os=linux ;; Darwin) os=darwin ;; *) echo "Unsupported system: $(uname -s)"; exit 1 ;; esac
case "$(uname -m)" in x86_64|amd64) cpu=amd64 ;; arm64|aarch64) cpu=arm64 ;; *) echo "Unsupported processor: $(uname -m)"; exit 1 ;; esac
npm install --prefix "$VENV/foundry" --ignore-scripts --no-fund --no-audit \
    "@foundry-rs/forge-$os-$cpu@1.7.1" "@foundry-rs/anvil-$os-$cpu@1.7.1"
cp "$VENV"/foundry/node_modules/@foundry-rs/*/bin/* "$VENV/bin/"
chmod +x "$VENV/bin/forge" "$VENV/bin/anvil"
export VIRTUAL_ENV="$VENV"
"$VENV/bin/solc-select" install 0.8.28
cp "$VENV/.solc-select/artifacts/solc-0.8.28/solc-0.8.28" "$VENV/bin/solc"
chmod +x "$VENV/bin/solc"
echo "Done. In each new terminal run:  source env.sh"
