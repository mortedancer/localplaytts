# Thin wrapper around scripts/manage.py. PowerShell 5.1 compatible.
# restart drains the API (POST /admin/drain) and waits --drain-timeout seconds; pass --force to restart anyway.
$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = Split-Path -Parent $ScriptDir
$Manage = Join-Path $Root "scripts\manage.py"
$VenvPy = Join-Path $Root ".venv\Scripts\python.exe"
if (Test-Path $VenvPy) {
    $Py = $VenvPy
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $Py = "py"
    & py -3.10 $Manage @args
    exit $LASTEXITCODE
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $Py = "python"
} else {
    Write-Error "Python 3.10+ not found. Install Python or create .venv first."
    exit 1
}
& $Py $Manage @args
exit $LASTEXITCODE
