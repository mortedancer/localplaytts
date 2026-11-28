Русская версия. English: [OPERATIONS.md](OPERATIONS.md).

# Эксплуатация ПьесаОзвучка (LocalPlayTTS)

Управление процессами, деплой и диагностика — через `scripts/manage.py` и тонкие обёртки `scripts/manage.sh` (Linux) и `scripts/manage.ps1` (PowerShell 5.1). Скрипт не ставит пакеты при каждом старте и не убивает чужие процессы.

## Команды

Из корня репозитория:

```powershell
.\scripts\manage.ps1 <команда> [цель] [опции]
```

```bash
./scripts/manage.sh <команда> [цель] [опции]
# или:
.venv/bin/python scripts/manage.py <команда> ...
```

Цели: `api`, `web` (production-preview), `dev` (Vite), `all`.

| Команда | Назначение |
|---|---|
| `start [цель]` | Запуск. Для `web` сначала собирает UI, если сборка устарела. |
| `stop [цель]` | Останавливает **только** процессы этого проекта (совпадение pid-файла и командной строки). |
| `restart [цель]` | `stop`, затем `start`. |
| `status [цель]` | Состояние и **фактические** порты, health API. |
| `logs [цель] [-n 80]` | Хвост `var/<сервис>.log`. |
| `gpu-unload` | `POST /api/v1/system/gpu/unload`, печатает VRAM до/после или «нет данных». |
| `deploy` / `update` | Обновление: `git pull` если есть remote (иначе no-op), `pip` в существующий `.venv`, `npm ci` + `build`, запись в `var/deploy_history.jsonl`. **Никогда не делает push.** |
| `rollback` | Откат к предыдущему записанному деплою через `git checkout --detach` и пересборку. Без `--yes` только план. **Отказ, если дерево грязное** (никакого `reset --hard`). |
| `doctor` | Проверка окружения (см. ниже). |
| `autostart install` / `uninstall` | Windows: задача Планировщика (`schtasks`). По умолчанию **dry-run**; для выполнения нужен `--yes`. На Linux не ставится — печатается пример systemd --user. |

PID и логи лежат в `var/` (каталог уже в `.gitignore`, это не `dist/` / `build/` / `.cache`).

## Порты

По умолчанию: **API 4120**, **dev (Vite) 4100**, **web (preview) 4174**. Порты **4173, 8787, 5090 и 3181–3183 занимать нельзя** (4173 — чужой vite на ПК; `restart web` без `--port` его не трогает) — менеджер откажется их использовать и не будет ничего на них останавливать.

Если порт занят **чужим** процессом (например, посторонний `node` на нужном порту), старт откажется с текстом, кто держит порт, и предложит другой:

```powershell
.\scripts\manage.ps1 start web --port 4175
```

Переопределение (в порядке приоритета):

1. флаг `--port` (только вместе с одной целью: `api`, `web` или `dev`);
2. переменные окружения `LOCALPLAYTTS_API_PORT` (или уже существующая `LOCALPLAYTTS_PORT`), `LOCALPLAYTTS_WEB_PORT`, `LOCALPLAYTTS_DEV_PORT`, `LOCALPLAYTTS_HOST`;
3. последний использованный набор в `var/ports.json`;
4. необязательный файл `config/ports.json` (`{"api": 4120, "web": 4174, "dev": 4100, "host": "127.0.0.1"}`);
5. значения по умолчанию.

`status` и `doctor` показывают именно фактические порты. При старте `web`/`dev` выставляется `VITE_API_URL` на текущий API, UI пересобирается при смене URL или коммита. CORS API разрешает любой origin (`allow_origins=["*"]`), поэтому смена preview/dev-порта не ломает браузерные запросы.

## Запуск API

`manage start api` поднимает уже существующий `.venv` так:

```text
PYTHONPATH=src  .venv/…/python -m localplaytts --host 127.0.0.1 --port 4120 --data-dir <data>
```

Скрипты `scripts/run_api.sh` / `run_api.ps1` по-прежнему сами создают venv и делают `pip install` — для повседневного старта используйте `manage`, чтобы не переустанавливать пакеты каждый раз.

TTS-бэкенд (pc-run-fixes #6) выбирается так: переменная `LOCALPLAYTTS_TTS_BACKEND` → сохранённый выбор в `<data>/settings.json` → `mock`. Сохранить выбор один раз:

```powershell
.\scripts\manage.ps1 start api --backend qwen     # или: restart api --backend qwen
.\scripts\manage.ps1 backend                      # показать, что будет при следующем запуске и откуда
```

То же переключается в UI (Настройки → Общие → «TTS-бэкенд при запуске API»), применяется после `restart api`. Для API менеджер выставляет `HF_HUB_OFFLINE=1`, если переменная не задана.

`stop`/`restart` без pid-файла (сервис запускали вручную или файл потерян) ищут **свой** процесс по порту: текущий/сохранённый порт, порт из meta и известные порты ПК (web 4174, api 4120, dev 4100). Чужой процесс на порту не трогается — только сообщение. `restart` поднимает сервис на том порту, где нашёл его.

Проверка: `http://127.0.0.1:4120/api/v1/health`.

## deploy / update / rollback

- `git pull --ff-only`, только если настроен remote. Если remote нет — сообщение и пропуск. Push не выполняется никогда.
- `pip install -r requirements-gpu.txt` в **существующий** `.venv` — по умолчанию только на Windows. На Linux / CI / dev-box используйте `--cpu` (`requirements.txt`) или `--dry-run`. Поставить GPU-колёса на не-Windows машина без `--dry-run` менеджер откажется.
- `npm ci` и `npm run build` в `web/` (на Linux сборка сериализуется через `flock /tmp/drama-build.lock`).
- Миграции SQLite аддитивные, применяются при старте API (`migrate_project_db`).
- Каждый успешный деплой дописывается в `var/deploy_history.jsonl`.
- `rollback --yes` проверяет, что дерево чистое (игнорируются только `screenmok/` и `screenmok.zip`), затем `git checkout --detach <предыдущий commit>` и пересборка. Чтобы вернуться: `git checkout main` (или имя ветки, которое менеджер напечатает).

## doctor

Проверяет:

- Python: **3.10 считается нормой**, 3.11 необязателен;
- проектный `.venv`;
- torch + CUDA — опционально, иначе «нет данных»;
- `ffmpeg`, `node` / `npm`;
- порты api/web/dev: свободны, заняты нами, или заняты чужим процессом (с фактическим номером);
- пути моделей: если есть `D:\models\LOCALPLAYTTS_PATHS.txt` (или `LOCALPLAYTTS_PATHS_FILE`), иначе settings/env;
- ключ xAI: только `has_key` и подпись «ключ сохранён (не проверен)» / «ключ не задан». **Значение ключа никогда не печатается**;
- `HF_HUB_OFFLINE` — рекомендуется `=1`, потому что все веса локальные;
- git `safe.directory` / dubious ownership: если обнаружено, печатается команда исправления, **сама она не выполняется**.

### Формат `LOCALPLAYTTS_PATHS.txt`

Ключ=путь, разбор терпимый: пустые строки, `#` и `;` комментарии, `export`, пробелы вокруг `=` или `:`, кавычки, JSON-экранированные `\\`, хвост ` # комментарий`. Пример:

```
# D:\models\LOCALPLAYTTS_PATHS.txt
LOCALPLAYTTS_QWEN_CUSTOMVOICE=D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-CustomVoice
LOCALPLAYTTS_QWEN_BASE=D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-Base
LOCALPLAYTTS_QWEN_VOICEDESIGN=D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-VoiceDesign
LOCALPLAYTTS_STRESS_LORA=D:\models\lora\qwen3-tts-12hz-1.7b-ru-stress-cf\lora
LOCALPLAYTTS_RUACCENT_WORKDIR=D:\models\ruaccent
```

Допускаются короткие имена (`qwen_base_path`, `ruaccent_workdir`, …). Ключи похожие на секреты (`XAI_KEY` и т.п.) игнорируются и не печатаются.

## Автозапуск

По умолчанию выключен. `autostart install` на Windows только печатает `schtasks /Create /TN LocalPlayTTS /SC ONLOGON …`. Для фактической установки: `autostart install --yes`. Снятие: `autostart uninstall [--yes]`. На Linux печатается пример user-unit systemd, файлы не создаются.

## Переменные окружения (кратко)

| Переменная | Смысл |
|---|---|
| `LOCALPLAYTTS_HOST` / `LOCALPLAYTTS_PORT` / `LOCALPLAYTTS_API_PORT` | адрес и порт API |
| `LOCALPLAYTTS_WEB_PORT` / `LOCALPLAYTTS_DEV_PORT` | preview и Vite |
| `LOCALPLAYTTS_API_URL` / `VITE_API_URL` | базовый URL API для UI |
| `LOCALPLAYTTS_TTS_BACKEND` | `mock` (по умолчанию) или `qwen` |
| `LOCALPLAYTTS_DATA_DIR` | данные и секреты (ключ только здесь) |
| `LOCALPLAYTTS_VAR_DIR` | pid/логи (по умолчанию `var/`) |
| `LOCALPLAYTTS_PATHS_FILE` | явный путь к `LOCALPLAYTTS_PATHS.txt` |
| `HF_HUB_OFFLINE` | рекомендуется `1` |
| `LOCALPLAYTTS_QWEN_*`, `LOCALPLAYTTS_STRESS_LORA`, `LOCALPLAYTTS_RUACCENT_WORKDIR` | пути моделей, если нет PATHS.txt |

Веса моделей этим репозиторием не скачиваются.

## settings.json: версия схемы (pc-run-fixes-2 #7)

С версии схемы 2 в `settings.json` хранятся только ключи, которые вы меняли сами (UI, PATCH /settings, `manage --backend`), и `settings_schema_version`. Все остальные берутся из текущих значений по умолчанию, поэтому новые дефолты доходят до установленной копии. Старый файл (без версии — полный дамп всех значений) мигрирует при первом старте API: значения, совпадающие с текущими дефолтами, перестают «закрепляться», осознанные значения (например, fcp/tg/LoRA = вкл) сохраняются, а автоматически записанный старый дефолт `qwen_deterministic: true` сбрасывается (он ломал клон на torch 2.11). Копия старого файла остаётся рядом: `settings.v1.json`. `manage doctor` файл не переписывает.
