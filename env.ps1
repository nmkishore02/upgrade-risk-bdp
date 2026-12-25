# Put the project's tools on PATH for this terminal:  . .\env.ps1
$env:PATH = "$PSScriptRoot\.tools\bin;$PSScriptRoot\.venv\Scripts;$env:PATH"
$env:VIRTUAL_ENV = "$PSScriptRoot\.venv"
$env:PYTHONUTF8 = "1"
