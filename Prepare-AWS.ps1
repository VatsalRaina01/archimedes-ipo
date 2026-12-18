$ErrorActionPreference='Stop'
$stage=Join-Path ([IO.Path]::GetTempPath()) ('archimedes-sam-'+[guid]::NewGuid())
New-Item -ItemType Directory -Path $stage | Out-Null
foreach($name in @('app.py','intake.py','accounts.py','briefing.py','engine.py','table_reader.py','controls.py','cloud.py','exports.py','filing.py','mapping.py','review_control.py','requirements.txt','template.yaml','templates','static','samples')) {
  Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $stage -Recurse
}
Write-Output "Clean SAM source directory: $stage"
Write-Output "Use this directory for sam build --use-container. Case files and local databases are excluded."
