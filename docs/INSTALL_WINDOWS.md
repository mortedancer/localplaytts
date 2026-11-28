# Installing LocalPlayTTS on Windows

Russian: [INSTALL_WINDOWS.ru.md](INSTALL_WINDOWS.ru.md).

Guide for a Windows PC: RTX 3080 10 GB, NVIDIA driver **621.24**, weights already on disk. The repository lives at `D:\LocalPlayTTS`, separate from the Qwen3-TTS `.venv`.

Short path: open PowerShell 5.1 and run:

```powershell
powershell -File D:\LocalPlayTTS\scripts\setup_windows.ps1
```

The same steps, done by hand, are below.

## 0. What should already be on disk

| What | Default path |
| --- | --- |
| CustomVoice 1.7B | `D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-CustomVoice` |
| Base 1.7B | `D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-Base` |
| VoiceDesign 1.7B | `D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-VoiceDesign` |
| Tokenizer | inside each directory, `speech_tokenizer\` |
| Stress LoRA | `D:\models\lora\qwen3-tts-12hz-1.7b-ru-stress-cf\lora` (`adapter.json` + `adapter.safetensors`, 34.9 MB) |
| RUAccent turbo3.1 | `D:\models\ruaccent` |
| This repository | `D:\LocalPlayTTS` |

Paths are set in the app settings and in config/env, and can be edited in the UI. If a directory is missing, the app writes a clear error and does not crash; weights are not downloaded from the network.

## 1. Create a venv in `D:\LocalPlayTTS`

Python **3.11**, if it is installed, otherwise **3.10**. The code is written for both.

```powershell
cd D:\LocalPlayTTS
py -3.11 -m venv .venv
# if 3.11 is missing:
# py -3.10 -m venv .venv
.\.venv\Scripts\python.exe -c "import sys; print(sys.version)"
```

This is a separate environment, not the `.venv` from `D:\models\Qwen3-TTS`.

## 2. Install PyTorch for CUDA 12.x

Driver **621.24** is newer than the minimum for CUDA 12.8 (570). Use the official **cu128** index — the current CUDA 12.x branch this driver supports (RTX 3080, Ampere 8.6).

Exact index:

```text
https://download.pytorch.org/whl/cu128
```

```powershell
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128
.\.venv\Scripts\python.exe -c "import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

Expect `True` and a name like `NVIDIA GeForce RTX 3080`.

If `nvidia-smi` shows CUDA Version 12.9 in the top-right corner, you can use `https://download.pytorch.org/whl/cu129` instead. Do not install a CUDA 13.x build if you want the 12.x line. Do not run `pip install torch` without an index — you will get a CPU or other wheel from PyPI.

## 3. The rest of the dependencies

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-gpu.txt
```

The file pulls in the project's minimum set (`requirements.txt`) plus `qwen-tts`, `soundfile`, and `ruaccent`. Torch is left out of it on purpose, so a PyPI wheel cannot overwrite it.

## 4. Set the paths

The defaults are already those in the table above. Change them only if the layout on disk is different:

- in the UI: **Settings** → “Models and local paths”;
- or the environment variables `LOCALPLAYTTS_QWEN_CUSTOMVOICE`, `LOCALPLAYTTS_QWEN_BASE`, `LOCALPLAYTTS_QWEN_VOICEDESIGN`, `LOCALPLAYTTS_STRESS_LORA`, `LOCALPLAYTTS_RUACCENT_WORKDIR`;
- or by editing `data/settings.json` after the first start.

For real voicing, turn on the Qwen backend (otherwise MockTTS stays):

```powershell
$env:LOCALPLAYTTS_TTS_BACKEND = "qwen"
```

or the same `tts_backend` field in Settings.

LoRA: the directory contains `adapter.json` (not `adapter_config.json`) and `adapter.safetensors`. The program accepts either config file name.

## 5. Smoke test: three modes, one phrase, GPU unload

```powershell
$env:LOCALPLAYTTS_TTS_BACKEND = "qwen"
.\.venv\Scripts\python.exe scripts\smoke_tts.py
```

The script loads CustomVoice, Base clone, and VoiceDesign in turn (only one model is in memory at a time), writes one line each under `data/smoke\`, unloads + `gc` + `torch.cuda.empty_cache`, and prints free VRAM before and after. If a path or CUDA is unavailable, you get a clear error rather than a silent crash. If memory is short, it will suggest clicking “Free GPU memory” in the UI.

## 6. Build the UI and start the app

You need Node.js and npm (LTS). Ports: API **4120**, dev UI **4100**, preview **4174**. Do not use 4173, 8787, 5090, or 3181–3183.

```powershell
cd D:\LocalPlayTTS\web
npm install
$env:VITE_API_URL = "http://127.0.0.1:4120"
$env:VITE_USE_MOCK = "false"
npm run build
```

Terminal 1 — API:

```powershell
cd D:\LocalPlayTTS
$env:LOCALPLAYTTS_TTS_BACKEND = "qwen"
.\scripts\run_api.ps1
# fallback:
# .\.venv\Scripts\python.exe -m uvicorn localplaytts.api.app:app --app-dir src --host 127.0.0.1 --port 4120
```

`scripts\run_api.ps1` and `scripts\run_api.cmd` work with PowerShell 5.1 and with cmd.

Terminal 2 — UI:

```powershell
cd D:\LocalPlayTTS\web
$env:VITE_API_URL = "http://127.0.0.1:4120"
$env:VITE_USE_MOCK = "false"
npm run dev
```

After `npm run build` you can run `npm run preview` instead of dev (port 4174). Open `http://127.0.0.1:4100` (dev) or `http://127.0.0.1:4174` (preview) in the browser.

The **“Free GPU memory”** button is in the status bar and in Settings: it unloads the model, collects garbage, clears the CUDA cache, and shows free VRAM before and after (or “no data” if CUDA is unavailable).

## Starting after the install

From here, `scripts\manage.ps1` is more convenient (`start`, `stop`, `status`, `doctor`, `deploy`). Commands, port changes, and autostart are described in [`OPERATIONS.md`](OPERATIONS.md) (Russian: [`OPERATIONS.ru.md`](OPERATIONS.ru.md)). The older `scripts\run_api.ps1` / `run_api.cmd` still create a venv and install packages on every launch.
