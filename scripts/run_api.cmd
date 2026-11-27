@echo off
setlocal
cd /d "%~dp0\.."
if "%LOCALPLAYTTS_PORT%"=="" set LOCALPLAYTTS_PORT=4120
if "%LOCALPLAYTTS_HOST%"=="" set LOCALPLAYTTS_HOST=127.0.0.1
for %%P in (8787 5090 3181 3182 3183) do (
  if "%LOCALPLAYTTS_PORT%"=="%%P" (
    echo port %LOCALPLAYTTS_PORT% is reserved; use 41xx (default 4120)
    exit /b 1
  )
)
if not exist ".venv\Scripts\python.exe" (
  py -3.10 -m venv .venv
  if errorlevel 1 python -m venv .venv
)
".venv\Scripts\python.exe" -m pip install -q -U pip
".venv\Scripts\python.exe" -m pip install -q -r requirements.txt
".venv\Scripts\python.exe" -m pip install -q -e .
".venv\Scripts\python.exe" -m localplaytts --host %LOCALPLAYTTS_HOST% --port %LOCALPLAYTTS_PORT%
