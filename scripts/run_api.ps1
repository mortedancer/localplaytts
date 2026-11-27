$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
if ((Split-Path -Leaf $Root) -eq "scripts") {
    $Root = Split-Path -Parent $Root
}
Set-Location $Root

$Port = 4120
if ($env:LOCALPLAYTTS_PORT) { $Port = [int]$env:LOCALPLAYTTS_PORT }
if (@(8787, 5090, 3181, 3182, 3183) -contains $Port) {
    Write-Error "port $Port is reserved; use 41xx (default 4120)"
    exit 1
}

$Py = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    $Py = "py -3.10"
} elseif (Get-Command python3.10 -ErrorAction SilentlyContinue) {
    $Py = "python3.10"
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $Py = "python"
} else {
    Write-Error "Python 3.10+ is required (this PC has 3.10.11). Install it or add py launcher to PATH."
    exit 1
}

if (-not (Test-Path ".venv")) {
    Invoke-Expression "$Py -m venv .venv"
}
& .\.venv\Scripts\python.exe -m pip install -q -U pip
& .\.venv\Scripts\python.exe -m pip install -q -r requirements.txt
& .\.venv\Scripts\python.exe -m pip install -q -e .
if (-not $env:LOCALPLAYTTS_HOST) { $env:LOCALPLAYTTS_HOST = "127.0.0.1" }
if (-not $env:LOCALPLAYTTS_PORT) { $env:LOCALPLAYTTS_PORT = "4120" }
& .\.venv\Scripts\python.exe -m localplaytts --host $env:LOCALPLAYTTS_HOST --port $env:LOCALPLAYTTS_PORT
