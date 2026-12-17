$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
$localPython = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python311\python.exe'
if (Test-Path $localPython) { & $localPython app.py } else { python app.py }
