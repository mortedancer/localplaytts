# ПьесаОзвучка (LocalPlayTTS)

Локальная веб-система для озвучки русских пьес и радиоспектаклей: импорт текста пьесы → персонажи → голоса → разметка (ударения, эмоции, паузы) → очередь генерации → таймлайн и сведение → экспорт.

* Бэкенд: FastAPI + SQLite + очередь asyncio (`src/localplaytts`), REST API (OpenAPI: [`docs/openapi.json`](docs/openapi.json)).
* Интерфейс: React + Vite (`web/`), ходит в это API.
* TTS локально: **Qwen3-TTS 1.7B** (CustomVoice — встроенные голоса, VoiceDesign — голос по описанию, Base — клонирование по вашему референсу).
* TTS в облаке (по желанию): **Fish Audio Drama 3** на RunPod Serverless через наш воркер [mortedancer/fish-drama3-runpod-worker](https://github.com/mortedancer/fish-drama3-runpod-worker).
* По умолчанию всё работает офлайн. Текст уходит с машины только в двух случаях: вы включили авторазметку xAI и подтвердили запрос, или выбрали облачный бэкенд RunPod.

> English summary is at the end of this file.

## Статус и планы

Это **ранняя версия (0.1)**, выложенная как есть. Она работает и используется на одном Windows-ПК с RTX 3080, но:

* интерфейс местами перегружен: создание персонажей, назначение голосов и запуск генерации пока самые запутанные места, их будем упрощать;
* «детектор каши» (ASR-проверка неразборчивых дублей) выключен по умолчанию: порог проверен только на одной сцене;
* прерывание ASR-проверки сейчас перезапускает воркер (≈20 с);
* облачный бэкенд RunPod проверен живьём на одной короткой сцене (см. ниже), длинные сцены и A40/A6000 не проверялись;
* установка рассчитана на Windows + NVIDIA; Linux поддерживается для разработки и mock-режима;
* документация API и руководство пользователя будут дополняться.

Ошибки и предложения — в Issues.

## Возможности

* Импорт пьесы из `.txt` / `.docx`: акты, сцены/явления, реплики, ремарки, автоматическое создание персонажей.
* Голоса: 9 встроенных голосов CustomVoice, VoiceDesign по текстовому описанию, клонирование по своему референсу (WAV + расшифровка) с проверкой громкости и кнопкой «Нормализовать громкость».
* Разметка: ударения (`о́`, RUAccent), эмоции `[устало]`, паузы `<break:700ms>`, `<emphasis>`, `<whisper>`, скорость `<rate:1.2>`, ремарки не озвучиваются.
* Авторазметка через xAI (опционально): оценка токенов и цены до отправки, подтверждение, лимиты на проект и день, кэш, журнал с CSV.
* Очередь генерации с повторами, проверкой результата (длина, тишина, «каша»), детерминированными seed.
* Таймлайн: клипы реплик, музыка, шумы, фейды; рендер микса; экспорт проекта в ZIP и импорт обратно.
* `scripts/manage.py`: start/stop/status/doctor/deploy/rollback/автозапуск.
* Язык интерфейса по умолчанию — английский; в «Настройки → Общие» его можно переключить на русский.
* Авторазметка xAI: если ответ не разбирается (оборванный JSON, дегенерация), часть помечается как сбой и автоматически повторяется ровно один раз.

## Требования

| Что | Значение |
|---|---|
| ОС | Windows 10/11 (основная), Linux (разработка, mock) |
| Python | 3.10 или 3.11 (код совместим с 3.10) |
| Node.js | 18+ (сборка интерфейса) |
| GPU для локального TTS | NVIDIA с ≥ 8 ГБ свободной VRAM для 1.7B (пик ≈ 5.9 ГБ на RTX 3070, bf16); 0.6B — на картах поменьше |
| Без GPU | работает `mock`-бэкенд (тишина/тон вместо речи) или облачный `runpod_fish` |
| ffmpeg | желателен (MP3/FLAC), для WAV не нужен |

### Модели (скачиваются вручную, репозиторий их не качает)

| Модель | Где взять | Лицензия |
|---|---|---|
| Qwen3-TTS-12Hz-1.7B-CustomVoice | [huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice) | Apache-2.0 |
| Qwen3-TTS-12Hz-1.7B-Base (клонирование) | [huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base) | Apache-2.0 |
| Qwen3-TTS-12Hz-1.7B-VoiceDesign | [huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign) | Apache-2.0 |
| Stress LoRA для русского (опционально, только Base) | [huggingface.co/siriusfreak/qwen3-tts-12hz-1.7b-ru-stress-cf](https://huggingface.co/siriusfreak/qwen3-tts-12hz-1.7b-ru-stress-cf) | Apache-2.0 |
| RUAccent turbo3.1 (опционально, ударения) | [huggingface.co/ruaccent/accentuator](https://huggingface.co/ruaccent/accentuator) | MIT |
| Fish Audio Drama 3 (только облачный бэкенд, на RunPod) | [huggingface.co/fishaudio/drama-3](https://huggingface.co/fishaudio/drama-3) | Fish Audio Community License v1.0 |

Пример загрузки: `huggingface-cli download Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice --local-dir D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-CustomVoice`. Пути к каталогам задаются в «Настройки → Общие», через переменные окружения (`.env.example`) или файл `PATHS.txt` (см. [`docs/OPERATIONS.md`](docs/OPERATIONS.md)). Если каталога нет, приложение пишет понятную ошибку и ничего не скачивает.

## Установка

### Windows

```powershell
git clone https://github.com/mortedancer/localplaytts.git D:\LocalPlayTTS
cd D:\LocalPlayTTS
powershell -File .\scripts\setup_windows.ps1      # .venv, зависимости, проверка CUDA
copy .env.example .env                            # по желанию: ключи и пути
```

Подробно, с torch/CUDA и путями к моделям: [`docs/INSTALL_WINDOWS.md`](docs/INSTALL_WINDOWS.md). GPU-зависимости — `requirements-gpu.txt`.

### Linux (разработка / mock)

```bash
git clone https://github.com/mortedancer/localplaytts.git && cd localplaytts
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt && pip install -e .
(cd web && npm ci)
cp .env.example .env   # по желанию
```

## Запуск

```powershell
.\scripts\manage.ps1 start all     # API на http://127.0.0.1:4120, интерфейс на http://127.0.0.1:4174
.\scripts\manage.ps1 status
.\scripts\manage.ps1 doctor        # диагностика: python, GPU, модели, ключи (значения ключей не печатаются)
```

Linux: `./scripts/manage.sh start all`. Только API: `python -m localplaytts --port 4120` (бэкенд TTS задаётся `LOCALPLAYTTS_TTS_BACKEND=mock|qwen|runpod_fish`). Документация API: http://127.0.0.1:4120/docs.

При старте `python -m localplaytts` читает `./.env` (уже заданные переменные окружения важнее). Данные проектов лежат в `./data/` (`LOCALPLAYTTS_DATA_DIR`), этот каталог в `.gitignore`.

## Быстрый пример: «Медведь» Чехова

В [`examples/chekhov_medved.txt`](examples/chekhov_medved.txt) — сокращённый фрагмент шутки А. П. Чехова «Медведь» (1888, общественное достояние): два явления, три персонажа (Попова, Смирнов, Лука).

1. Откройте интерфейс → «Новый проект» → «Импорт» → выберите `examples/chekhov_medved.txt`. Появятся 2 сцены и 3 персонажа.
2. «Голоса»: назначьте встроенные голоса CustomVoice, например Попова — `Serena`, Смирнов — `Dylan`, Лука — `Uncle_Fu`. Или задайте голос описанием (VoiceDesign): «пожилой слуга, ворчливый, мягкий».
3. По желанию: «Разметка» → локальные ударения или авторазметка xAI (покажет цену и попросит подтвердить).
4. «Очередь» → «Сгенерировать сцену». Готовые реплики появятся на таймлайне, оттуда — рендер микса и экспорт.

Через API то же самое:

```bash
API=http://127.0.0.1:4120/api/v1
PID=$(curl -s -X POST $API/projects -H 'Content-Type: application/json' -d '{"name":"Медведь"}' | python -c 'import sys,json;print(json.load(sys.stdin)["id"])')
curl -s -X POST $API/projects/$PID/import -F fmt=txt -F "text=<examples/chekhov_medved.txt"
curl -s $API/projects/$PID/characters
```

### Своя голосовая копия (клонирование)

Клонирование работает только по **вашему** референсу: в карточке персонажа загрузите WAV 5–15 с чистой речи (один голос, без музыки) и введите его точную расшифровку. Приложение проверит громкость и предложит нормализовать тихую запись. Используйте только свой голос или голос человека, который дал на это согласие. В репозитории нет ни одного референса реальных людей.

## Облачный бэкенд RunPod (Fish Audio Drama 3)

Бэкенд `runpod_fish` отправляет каждую реплику на ваш эндпоинт RunPod Serverless, где работает Fish Audio Drama 3 (35B MoE, 44.1 кГц, понимает русский и режиссёрские ремарки прямо в тексте). Удобно, если нет своей видеокарты на 48 ГБ: платите только за секунды GPU.

**Что умеет эндпоинт** (воркер [mortedancer/fish-drama3-runpod-worker](https://github.com/mortedancer/fish-drama3-runpod-worker)):

* синтез речи по тексту с ремарками `[устало, тихо]`, `[вздох]`, `[pause]`, тегами `<whisper>`, `<emphasis>`, `<fast>`, `<slow>`;
* клонирование голоса по референсу (base64 или URL) + его расшифровке, несколько референсов сразу;
* форматы wav/mp3/flac/opus, `seed`, `temperature`, `top_p`, `max_new_tokens`;
* действия `health` и `download_weights` (для сетевого тома), понятные коды ошибок (`TEXT_TOO_LONG`, `BAD_REFERENCE`, `CUDA_OOM`, `WEIGHTS_MISSING` …).

**Для чего мы его используем:** озвучка сцен целиком из этого приложения. Бэкенд превращает нашу разметку в синтаксис Drama 3 (паузы → `[short pause]`/`[pause]`/`[long pause]` или точная тишина, скорость → `<fast>`/`<slow>`, ударения снимаются), клонирует голос каждого персонажа по его референсу и расшифровке, ведёт счётчик расходов и **жёстко останавливает задание**, если следующая реплика превысила бы лимит. Подробно: [`docs/runpod_fish.md`](docs/runpod_fish.md).

### 1. Развернуть эндпоинт

По README воркера, коротко:

1. Образ `ghcr.io/mortedancer/fish-drama3-runpod-worker:v0.1.1` (публичный) или своя сборка из репозитория.
2. RunPod → Serverless → New Endpoint: GPU-пул `ADA_48_PRO` (L40/L40S/RTX 6000 Ada, срез «PRO 6000 MIG» исключить), CUDA 12.9–13.2, Active 0, Max 1, Idle 5 с, Execution timeout ≥ 900 с.
3. Веса: в поле *Model* укажите `fishaudio/drama-3` (cached model, без тома) или подключите сетевой том ≥ 80 ГБ и один раз вызовите `download_weights`.
4. Проверка: `{"input": {"action": "health"}}`.

### 2. Подключить к LocalPlayTTS

В `.env` (см. [`.env.example`](.env.example)):

```dotenv
LOCALPLAYTTS_TTS_BACKEND=runpod_fish
RUNPOD_API_KEY=            # ваш ключ RunPod
LOCALPLAYTTS_RUNPOD_ENDPOINT_ID=   # id вашего эндпоинта
```

Или в интерфейсе: «Настройки → Общие → TTS-бэкенд» = `runpod_fish`, в панели RunPod — Endpoint ID, ключ (сохраняется в `data/secrets/runpod_key`, интерфейс и API его никогда не показывают) и лимит на задание. После смены бэкенда перезапустите API. Для тестов без денег: `LOCALPLAYTTS_RUNPOD_TRANSPORT=mock`.

### 3. Пример запроса к эндпоинту напрямую

```bash
curl -s -X POST "https://api.runpod.ai/v2/$LOCALPLAYTTS_RUNPOD_ENDPOINT_ID/run" \
  -H "Authorization: Bearer $RUNPOD_API_KEY" -H 'Content-Type: application/json' \
  -d '{"input": {"text": "[раздражённо] Мне нужны деньги не послезавтра, а сегодня.", "format": "wav", "seed": 42}}'
# → {"id": "<job-id>", "status": "IN_QUEUE"}
curl -s "https://api.runpod.ai/v2/$LOCALPLAYTTS_RUNPOD_ENDPOINT_ID/status/<job-id>" -H "Authorization: Bearer $RUNPOD_API_KEY"
# → {"status": "COMPLETED", "executionTime": 2600, "output": {"audio_base64": "...", "sample_rate": 44100, "duration_sec": 3.1, "seed_used": 42, ...}}
```

Клон: добавьте `"reference_audio": ["<base64 WAV>"], "reference_text": ["Точная расшифровка референса."]`.

Python (как это делает бэкенд, упрощённо):

```python
import base64, os, time, httpx

base = "https://api.runpod.ai/v2/" + os.environ["LOCALPLAYTTS_RUNPOD_ENDPOINT_ID"]
h = {"Authorization": "Bearer " + os.environ["RUNPOD_API_KEY"]}
job = httpx.post(base + "/run", headers=h, json={"input": {
    "text": "[со вздохом] Ну вот! И не слушал бы, право.", "format": "wav", "seed": 7}}).json()
while True:
    st = httpx.get(base + "/status/" + job["id"], headers=h).json()
    if st["status"] in ("COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"):
        break
    time.sleep(2)
open("luka.wav", "wb").write(base64.b64decode(st["output"]["audio_base64"]))
```

### 4. Сколько стоит (замеры 27.11.2026, воркер v0.1.1)

* Цена пула ADA_48_PRO (L40/L40S/6000 Ada): **$1.89/ч = $0.000525 за секунду GPU** (flex).
* Холодный старт (cached model): ≈ 44–46 с оплачиваемого времени ≈ **$0.024** один раз на задание, пока воркер не остыл (idle 5 с).
* Скорость на L40S: RTF 0.52–0.77 — 27 с речи за 14 с GPU (≈ $0.0075).
* Сцена из 6 реплик с клонированием двух голосов: **≈ $0.02** (счётчик приложения $0.0207, сходится с биллингом RunPod).
* Две реплики с холодного старта: $0.0255 по биллингу, счётчик приложения $0.0285 (счётчик слегка завышает — это намеренно).

Цены RunPod меняются; актуальная цена задаётся в настройке `runpod_fish_gpu_price_usd_per_s`.

### Лицензия Fish Audio

> **Template only; weights are downloaded by you from HF under the [Fish Audio Community License v1.0](https://huggingface.co/fishaudio/drama-3/blob/main/LICENSE). Built with Fish Audio. You become the licensee; exposing your endpoint to third parties for their own speech generation is a Hosted Service and needs a separate license from Fish Audio (business@fish.audio). Voice cloning only with the speaker's consent (§IV(b)).**

These Fish Audio Materials are licensed under the Fish Audio Community License, Version 1.0. Copyright © 39 AI, INC. All Rights Reserved. Этот репозиторий не содержит весов и кода Fish Audio; подробности — в README воркера.

## Авторазметка xAI (опционально)

Модуль выключен по умолчанию. Включите его в «Настройки → Модули», ключ положите в `.env` (`XAI_API_KEY=...`) или введите в «Настройки → xAI» (сохраняется в `data/secrets/xai_key`, в ответах API и логах не печатается). Перед каждым запросом показывается оценка токенов и цены; выше порога (8000 токенов или $0.05) нужно явное подтверждение. Модель по умолчанию `grok-4.3-latest`, тарифы правятся в настройках.
Если ответ модели не разбирается (оборванный JSON или дегенерация), часть получает статус `failed_parse` и автоматически повторяется ровно один раз; третьего вызова нет. У каждого запроса задаётся `max_completion_tokens`.

## Тесты

```bash
pytest                       # бэкенд, без GPU, сети и ключей (xAI и RunPod — mock-транспорты)
cd web && npm test           # vitest
cd web && npx tsc --noEmit -p tsconfig.app.json
cd web && npx playwright test   # e2e, нужен установленный браузер Playwright
```

## Структура

```
src/localplaytts/   бэкенд: api, parse, markup, tts (qwen, runpod_fish, mock), xai, export, ops
web/                интерфейс (React + Vite), e2e на Playwright
tests/              pytest
examples/           пример пьесы (Чехов, «Медведь»)
docs/               установка, эксплуатация, модель данных, runpod_fish, openapi.json (EN + `.ru.md`)
scripts/            manage, run_api, setup_windows, A/B-скрипт Qwen
```

## Лицензия

Код — [MIT](LICENSE). Модели и их веса распространяются под своими лицензиями (таблица выше) и в репозиторий не входят.

---

## English

**LocalPlayTTS** is a local web app for voicing Russian stage and radio plays: import a script, get characters, assign voices, mark up stress/emotions/pauses, queue generation, arrange the timeline and export the mix.

* Local TTS: **Qwen3-TTS 1.7B** (CustomVoice built-in speakers, VoiceDesign, Base voice cloning from your own reference). NVIDIA GPU with ≥ 8 GB free VRAM; weights are downloaded manually from Hugging Face (Apache-2.0).
* Optional cloud TTS: **Fish Audio Drama 3** on RunPod Serverless via [mortedancer/fish-drama3-runpod-worker](https://github.com/mortedancer/fish-drama3-runpod-worker). Set `LOCALPLAYTTS_TTS_BACKEND=runpod_fish`, `RUNPOD_API_KEY`, `LOCALPLAYTTS_RUNPOD_ENDPOINT_ID` in `.env`. Measured on L40S: $0.000525/GPU-second, ~45 s billed cold start, a 6-line cloned scene ≈ $0.02. The app keeps a spend counter with a hard per-job limit. Fish Audio Drama 3 is under the Fish Audio Community License v1.0 (see the quote above).
* Optional xAI auto-markup with a cost estimate and explicit confirmation; key in `.env` (`XAI_API_KEY`).
* The default interface language is English; switch to Russian in Settings → General.
* If an xAI answer is unusable (truncated JSON or degeneration) the part is marked `failed_parse` and retried once.
* Example: `examples/chekhov_medved.txt` (Chekhov, «The Bear», 1888, public domain).
* Status: early version (0.1), published as is; see «Статус и планы».
* Quick start: `pip install -r requirements.txt && pip install -e .`, `cd web && npm ci`, then `./scripts/manage.sh start all` (API :4120, UI :4174). Tests: `pytest`, `npm test`.
* License: MIT for the code; models keep their own licenses.
