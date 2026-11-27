# PowerShell 5.1-compatible setup for D:\LocalPlayTTS
# Run from a normal PowerShell window:  powershell -File D:\LocalPlayTTS\scripts\setup_windows.ps1
$ErrorActionPreference = 'Stop'
$Root = 'D:\LocalPlayTTS'
if (-not (Test-Path $Root)) {
  Write-Error "Каталог $Root не найден. Клонируйте или скопируйте репозиторий сюда."
}

Set-Location $Root

function Invoke-Py {
  param([string[]]$PyArgs)
  if (Get-Command py -ErrorAction SilentlyContinue) {
    & py @PyArgs
    return $LASTEXITCODE
  }
  if (Get-Command python -ErrorAction SilentlyContinue) {
    & python @PyArgs
    return $LASTEXITCODE
  }
  Write-Error "Не найден ни 'py', ни 'python' в PATH."
  return 1
}

Write-Host "=== 1. Virtualenv (3.11 if available, else 3.10) ==="
$venvPython = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPython)) {
  $created = $false
  if ((Get-Command py -ErrorAction SilentlyContinue)) {
    & py -3.11 -m venv .venv
    if ($LASTEXITCODE -eq 0 -and (Test-Path $venvPython)) { $created = $true }
    if (-not $created) {
      & py -3.10 -m venv .venv
      if ($LASTEXITCODE -eq 0 -and (Test-Path $venvPython)) { $created = $true }
    }
  }
  if (-not $created) {
    $code = Invoke-Py @('-m', 'venv', '.venv')
    if ($code -ne 0 -or -not (Test-Path $venvPython)) {
      Write-Error "Не удалось создать .venv. Установите Python 3.11 (или 3.10) и повторите."
    }
  }
}

& $venvPython -c "import sys; print('venv', sys.version)"

Write-Host "=== 2. PyTorch CUDA 12.8 (driver 621.24 / RTX 3080) ==="
Write-Host "Index: https://download.pytorch.org/whl/cu128"
& $venvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { Write-Error "pip upgrade failed" }
& $venvPython -m pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128
if ($LASTEXITCODE -ne 0) { Write-Error "torch cu128 install failed" }

Write-Host "=== 3. Project + qwen-tts + ruaccent ==="
& $venvPython -m pip install -r requirements-gpu.txt
if ($LASTEXITCODE -ne 0) { Write-Error "requirements-gpu.txt failed" }

Write-Host "=== 4. CUDA smoke (optional check) ==="
& $venvPython -c "import torch; print('torch', torch.__version__, 'cuda', torch.cuda.is_available(), 'device', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'none')"

Write-Host "Default model paths are already in settings (CustomVoice / Base / VoiceDesign / LoRA / RUAccent)."
Write-Host "Edit them in the UI (Настройки) if your layout differs."

Write-Host "=== 5. TTS smoke: load each mode, one line, free VRAM ==="
& $venvPython scripts\smoke_tts.py
if ($LASTEXITCODE -ne 0) {
  Write-Warning "smoke_tts.py finished with errors. Check paths and VRAM, then retry."
}

Write-Host "=== 6. UI build ==="
if (Get-Command npm -ErrorAction SilentlyContinue) {
  Set-Location (Join-Path $Root 'web')
  npm install
  if ($LASTEXITCODE -ne 0) { Write-Error "npm install failed" }
  $env:VITE_API_URL = 'http://127.0.0.1:4120'
  $env:VITE_USE_MOCK = 'false'
  npm run build
  if ($LASTEXITCODE -ne 0) { Write-Error "npm run build failed" }
  Set-Location $Root
} else {
  Write-Warning "npm не найден — соберите UI позже: cd web; npm install; npm run build"
}

Write-Host ""
Write-Host "Запуск API (новый терминал):"
Write-Host "  $venvPython -m uvicorn localplaytts.api.app:app --app-dir src --host 127.0.0.1 --port 4120"
Write-Host "или scripts\run_api.ps1 / scripts\run_api.cmd"
Write-Host "Запуск UI (ещё один терминал):"
Write-Host "  cd web; npm run dev"
Write-Host "  либо npm run preview  (порт 4174) после npm run build"
Write-Host "Готово."
