$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$env:PYTHONPATH = "src"
Write-Host "Starting Zhuowei Workbench on http://127.0.0.1:8780/ ..." -ForegroundColor Cyan
python -m zhuowei_workbench serve --host 127.0.0.1 --port 8780
