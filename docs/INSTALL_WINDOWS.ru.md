Русская версия. English: [INSTALL_WINDOWS.md](INSTALL_WINDOWS.md).

# Установка LocalPlayTTS (ПьесаОзвучка) на Windows

Инструкция для Windows-ПК: RTX 3080 10 ГБ, драйвер NVIDIA **621.24**, веса уже скачаны. Репозиторий живёт в `D:\LocalPlayTTS`, отдельно от `.venv` репозитория Qwen3-TTS.

Краткий путь: открыть PowerShell 5.1 и выполнить:

```powershell
powershell -File D:\LocalPlayTTS\scripts\setup_windows.ps1
```

Ниже те же шаги вручную.

## 0. Что уже должно быть на диске

| Что | Путь по умолчанию |
| --- | --- |
| CustomVoice 1.7B | `D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-CustomVoice` |
| Base 1.7B | `D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-Base` |
| VoiceDesign 1.7B | `D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-VoiceDesign` |
| Токенизатор | внутри каждого каталога, `speech_tokenizer\` |
| Stress LoRA | `D:\models\lora\qwen3-tts-12hz-1.7b-ru-stress-cf\lora` (`adapter.json` + `adapter.safetensors`, 34.9 MB) |
| RUAccent turbo3.1 | `D:\models\ruaccent` |
| Этот репозиторий | `D:\LocalPlayTTS` |

Пути задаются в настройках приложения и в config/env и их можно править в UI. Если каталог не найден, приложение пишет понятную ошибку и не падает; веса из сети не скачиваются.

## 1. Создать venv в `D:\LocalPlayTTS`

Python **3.11**, если он установлен, иначе **3.10**. Код рассчитан на оба.

```powershell
cd D:\LocalPlayTTS
py -3.11 -m venv .venv
# если 3.11 нет:
# py -3.10 -m venv .venv
.\.venv\Scripts\python.exe -c "import sys; print(sys.version)"
```

Это отдельное окружение, не `.venv` из `D:\models\Qwen3-TTS`.

## 2. Поставить PyTorch под CUDA 12.x

Драйвер **621.24** новее минимума для CUDA 12.8 (570). Берём официальный индекс **cu128** — это актуальная ветка CUDA 12.x, которую этот драйвер точно поддерживает (RTX 3080, Ampere 8.6).

Точный индекс:

```text
https://download.pytorch.org/whl/cu128
```

```powershell
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128
.\.venv\Scripts\python.exe -c "import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

Ожидается `True` и имя вида `NVIDIA GeForce RTX 3080`.

Если `nvidia-smi` в правом верхнем углу показывает CUDA Version 12.9, можно вместо этого взять `https://download.pytorch.org/whl/cu129`. Не ставьте сборку CUDA 13.x, если явно хотите линейку 12.x. Не ставьте `pip install torch` без индекса — попадёт CPU-или-другая сборка с PyPI.

## 3. Остальные зависимости

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-gpu.txt
```

Файл подтянет минимальный набор проекта (`requirements.txt`) плюс `qwen-tts`, `soundfile` и `ruaccent`. Torch в него не входит как раз затем, чтобы его не перетёрло колесом с PyPI.

## 4. Прописать пути

Значения по умолчанию уже те, что в таблице выше. Менять нужно только если раскладка на диске другая:

- в UI: **Настройки** → блок «Модели и локальные пути»;
- или переменные окружения `LOCALPLAYTTS_QWEN_CUSTOMVOICE`, `LOCALPLAYTTS_QWEN_BASE`, `LOCALPLAYTTS_QWEN_VOICEDESIGN`, `LOCALPLAYTTS_STRESS_LORA`, `LOCALPLAYTTS_RUACCENT_WORKDIR`;
- или правкой `data/settings.json` после первого запуска.

Для озвучки включите бэкенд Qwen (иначе останется MockTTS):

```powershell
$env:LOCALPLAYTTS_TTS_BACKEND = "qwen"
```

или то же поле `tts_backend` в настройках.

LoRA: в каталоге лежит `adapter.json` (не `adapter_config.json`) и `adapter.safetensors`. Программа принимает оба имени конфига.

## 5. Дымовой тест: три режима, одна фраза, освобождение GPU

```powershell
$env:LOCALPLAYTTS_TTS_BACKEND = "qwen"
.\.venv\Scripts\python.exe scripts\smoke_tts.py
```

Скрипт по очереди загружает CustomVoice, Base clone и VoiceDesign (в памяти всегда только одна модель), пишет по одной реплике в `data/smoke\`, вызывает выгрузку + `gc` + `torch.cuda.empty_cache` и печатает свободную VRAM до и после. Если путь или CUDA недоступны, будет понятная ошибка, а не падение без текста. При нехватке памяти появится подсказка нажать в UI «Освободить память GPU».

## 6. Собрать UI и запустить приложение

Нужны Node.js и npm (LTS). Порты: API **4120**, dev-UI **4100**, preview **4174**. Не занимайте 4173, 8787, 5090, 3181–3183.

```powershell
cd D:\LocalPlayTTS\web
npm install
$env:VITE_API_URL = "http://127.0.0.1:4120"
$env:VITE_USE_MOCK = "false"
npm run build
```

Терминал 1 — API:

```powershell
cd D:\LocalPlayTTS
$env:LOCALPLAYTTS_TTS_BACKEND = "qwen"
.\scripts\run_api.ps1
# запасной вариант:
# .\.venv\Scripts\python.exe -m uvicorn localplaytts.api.app:app --app-dir src --host 127.0.0.1 --port 4120
```

`scripts\run_api.ps1` и `scripts\run_api.cmd` совместимы с PowerShell 5.1 и с cmd.

Терминал 2 — UI:

```powershell
cd D:\LocalPlayTTS\web
$env:VITE_API_URL = "http://127.0.0.1:4120"
$env:VITE_USE_MOCK = "false"
npm run dev
```

После `npm run build` можно вместо dev поднять `npm run preview` (порт 4174). Откройте в браузере `http://127.0.0.1:4100` (dev) или `http://127.0.0.1:4174` (preview).

Кнопка **«Освободить память GPU»** есть в статусной строке и в Настройках: выгружает модель, собирает мусор, чистит кэш CUDA и показывает свободную VRAM до и после (либо «нет данных», если CUDA недоступна).

## Запуск после установки

Дальше удобнее `scripts\manage.ps1` (`start`, `stop`, `status`, `doctor`, `deploy`). Описание команд, смена портов и автозапуск — в [`OPERATIONS.md`](OPERATIONS.md). Старые `scripts\run_api.ps1` / `run_api.cmd` по-прежнему создают venv и ставят пакеты при каждом запуске.

