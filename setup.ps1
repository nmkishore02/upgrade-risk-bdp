# One-time setup: Python environment, Foundry and the Solidity compiler, all inside .tools and .venv
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
# Use the newest Python that the packages are known to support (3.10 to 3.14)
$py = @("python")
if (Get-Command py -ErrorAction SilentlyContinue) {
    foreach ($v in "3.14", "3.13", "3.12", "3.11", "3.10") {
        $ErrorActionPreference = "Continue"       # a missing version writes to the error stream
        & py "-$v" -c "pass" *> $null
        $found = $LASTEXITCODE -eq 0
        $ErrorActionPreference = "Stop"
        if ($found) { $py = @("py", "-$v"); break }
    }
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { throw "Node.js is needed: install it from nodejs.org" }
if (-not (Test-Path .venv)) { $rest = @($py | Select-Object -Skip 1); & $py[0] @rest -m venv .venv }
& .venv\Scripts\python -m pip install -q -e ".[dev]"
if ($LASTEXITCODE) { throw "pip install failed" }
npm install --prefix .tools --ignore-scripts --no-fund --no-audit "@foundry-rs/forge-win32-amd64@1.7.1" "@foundry-rs/anvil-win32-amd64@1.7.1"
if ($LASTEXITCODE) { throw "npm install failed" }
$env:VIRTUAL_ENV = "$PSScriptRoot\.venv"
& .venv\Scripts\solc-select install 0.8.28
New-Item -ItemType Directory -Force .tools\bin | Out-Null
Copy-Item .tools\node_modules\@foundry-rs\*\bin\*.exe .tools\bin
Copy-Item .venv\.solc-select\artifacts\solc-0.8.28\solc-0.8.28 .tools\bin\solc.exe
Write-Host "Done. In each new terminal run:  . .\env.ps1"
