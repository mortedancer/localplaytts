# Operating LocalPlayTTS

Russian: [OPERATIONS.ru.md](OPERATIONS.ru.md).

Process management, deploy, and diagnostics go through `scripts/manage.py` and thin wrappers `scripts/manage.sh` (Linux) and `scripts/manage.ps1` (PowerShell 5.1). The script does not install packages on every start and does not kill other people's processes. CLI output is English by default; use `--locale ru` or `LOCALPLAYTTS_LOCALE=ru` for Russian. Argparse help is always English.

## Commands

From the repository root:

```powershell
.\scripts\manage.ps1 <command> [target] [options]
```

```bash
./scripts/manage.sh <command> [target] [options]
# or:
.venv/bin/python scripts/manage.py <command> ...
```

Targets: `api`, `web` (production preview), `dev` (Vite), `all`.

| Command | Purpose |
|---|---|
| `start [target]` | Start. For `web`, builds the UI first if the build is stale. |
| `stop [target]` | Stops **only** this project's processes (pid-file and command line must match). |
| `restart [target]` | `stop`, then `start`. |
| `status [target]` | State and **actual** ports, API health. |
| `logs [target] [-n 80]` | Tail of `var/<service>.log`. |
| `gpu-unload` | `POST /api/v1/system/gpu/unload`, prints VRAM before/after or “no data”. |
| `deploy` / `update` | Update: `git pull` if a remote exists (otherwise a no-op), `pip` into the existing `.venv`, `npm ci` + `build`, a line in `var/deploy_history.jsonl`. **Never pushes.** |
| `rollback` | Roll back to the previous recorded deploy with `git checkout --detach` and a rebuild. Without `--yes`, print the plan only. **Refuses a dirty tree** (no `reset --hard`). |
| `doctor` | Environment check (see below). |
| `autostart install` / `uninstall` | Windows: a Task Scheduler task (`schtasks`). Dry-run by default; `--yes` is required to apply. On Linux it is not installed — a systemd --user example is printed. |

PIDs and logs live in `var/` (the directory is already in `.gitignore`; this is not `dist/` / `build/` / `.cache`).

## Ports

Defaults: **API 4120**, **dev (Vite) 4100**, **web (preview) 4174**. Ports **4173, 8787, 5090, and 3181–3183 must not be taken** (4173 is someone else's Vite on the PC; `restart web` without `--port` will not touch it) — the manager will refuse to use them and will not stop anything on them.

If the port is taken by a **foreign** process (for example an unrelated `node` on the port you want), start refuses, says who holds the port, and suggests another:

```powershell
.\scripts\manage.ps1 start web --port 4175
```

Overrides, in priority order:

1. the `--port` flag (only together with a single target: `api`, `web`, or `dev`);
2. environment variables `LOCALPLAYTTS_API_PORT` (or the existing `LOCALPLAYTTS_PORT`), `LOCALPLAYTTS_WEB_PORT`, `LOCALPLAYTTS_DEV_PORT`, `LOCALPLAYTTS_HOST`;
3. the last used set in `var/ports.json`;
4. the optional file `config/ports.json` (`{"api": 4120, "web": 4174, "dev": 4100, "host": "127.0.0.1"}`);
5. the defaults.

`status` and `doctor` show the actual ports. When `web`/`dev` starts, `VITE_API_URL` is set to the current API, and the UI is rebuilt if the URL or the commit changes. The API CORS allows any origin (`allow_origins=["*"]`), so changing the preview/dev port does not break browser requests.

## Starting the API

`manage start api` uses the existing `.venv` like this:

```text
PYTHONPATH=src  .venv/…/python -m localplaytts --host 127.0.0.1 --port 4120 --data-dir <data>
```

The `scripts/run_api.sh` / `run_api.ps1` scripts still create a venv and run `pip install` themselves — use `manage` for everyday starts so packages are not reinstalled every time.

The TTS backend (pc-run-fixes #6) is chosen as: `LOCALPLAYTTS_TTS_BACKEND` → the saved choice in `<data>/settings.json` → `mock`. Save the choice once:

```powershell
.\scripts\manage.ps1 start api --backend qwen     # or: restart api --backend qwen
.\scripts\manage.ps1 backend                      # show what the next start will use, and from where
```

The same switch is in the UI (Settings → General → “TTS backend when the API starts”) and takes effect after `restart api`. For the API the manager sets `HF_HUB_OFFLINE=1` if the variable is unset.

`stop`/`restart` without a pid file (the service was started by hand, or the file was lost) look for **our** process by port: the current/saved port, the port from meta, and the known PC ports (web 4174, api 4120, dev 4100). A foreign process on the port is not touched — only a message. `restart` brings the service up on the port where it found it.

Check: `http://127.0.0.1:4120/api/v1/health`.

## deploy / update / rollback

- `git pull --ff-only`, only if a remote is configured. If there is no remote — a message and a skip. Push is never performed.
- `pip install -r requirements-gpu.txt` into the **existing** `.venv` — by default only on Windows. On Linux / CI / the dev box use `--cpu` (`requirements.txt`) or `--dry-run`. The manager will refuse to install GPU wheels on a non-Windows machine without `--dry-run`.
- `npm ci` and `npm run build` in `web/` (on Linux the build is serialized through `flock /tmp/drama-build.lock`).
- SQLite migrations are additive and run when the API starts (`migrate_project_db`).
- Each successful deploy is appended to `var/deploy_history.jsonl`.
- `rollback --yes` checks that the tree is clean (`screenmok/` and `screenmok.zip` are ignored), then `git checkout --detach <previous commit>` and a rebuild. To return: `git checkout main` (or the branch name the manager prints).

## doctor

Checks:

- Python: **3.10 is accepted as normal**, 3.11 is optional;
- the project's `.venv`;
- torch + CUDA — optional, otherwise “no data”;
- `ffmpeg`, `node` / `npm`;
- api/web/dev ports: free, held by us, or held by a foreign process (with the actual number);
- model paths: `D:\models\LOCALPLAYTTS_PATHS.txt` (or `LOCALPLAYTTS_PATHS_FILE`) if present, otherwise settings/env;
- the xAI key: only `has_key` and the label “Key saved (not verified)” / “No key is set”. **The key value is never printed**;
- `HF_HUB_OFFLINE` — `=1` is recommended, because all weights are local;
- git `safe.directory` / dubious ownership: if detected, the fix command is printed and **is not run**.

### `LOCALPLAYTTS_PATHS.txt` format

Key=path, parsed loosely: empty lines, `#` and `;` comments, `export`, spaces around `=` or `:`, quotes, JSON-escaped `\\`, a trailing ` # comment`. Example:

```
# D:\models\LOCALPLAYTTS_PATHS.txt
LOCALPLAYTTS_QWEN_CUSTOMVOICE=D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-CustomVoice
LOCALPLAYTTS_QWEN_BASE=D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-Base
LOCALPLAYTTS_QWEN_VOICEDESIGN=D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-VoiceDesign
LOCALPLAYTTS_STRESS_LORA=D:\models\lora\qwen3-tts-12hz-1.7b-ru-stress-cf\lora
LOCALPLAYTTS_RUACCENT_WORKDIR=D:\models\ruaccent
```

Short names are also accepted (`qwen_base_path`, `ruaccent_workdir`, …). Keys that look like secrets (`XAI_KEY` and the like) are ignored and not printed.

## Autostart

Off by default. `autostart install` on Windows only prints `schtasks /Create /TN LocalPlayTTS /SC ONLOGON …`. To actually install: `autostart install --yes`. Remove: `autostart uninstall [--yes]`. On Linux a systemd user-unit example is printed; no files are created.

## Environment variables (short)

| Variable | Meaning |
|---|---|
| `LOCALPLAYTTS_HOST` / `LOCALPLAYTTS_PORT` / `LOCALPLAYTTS_API_PORT` | API address and port |
| `LOCALPLAYTTS_WEB_PORT` / `LOCALPLAYTTS_DEV_PORT` | preview and Vite |
| `LOCALPLAYTTS_API_URL` / `VITE_API_URL` | API base URL for the UI |
| `LOCALPLAYTTS_TTS_BACKEND` | `mock` (default) or `qwen` |
| `LOCALPLAYTTS_DATA_DIR` | data and secrets (the key lives only here) |
| `LOCALPLAYTTS_VAR_DIR` | pid/logs (default `var/`) |
| `LOCALPLAYTTS_PATHS_FILE` | explicit path to `LOCALPLAYTTS_PATHS.txt` |
| `LOCALPLAYTTS_LOCALE` | CLI/UI locale: `en` (default) or `ru` |
| `HF_HUB_OFFLINE` | `1` is recommended |
| `LOCALPLAYTTS_QWEN_*`, `LOCALPLAYTTS_STRESS_LORA`, `LOCALPLAYTTS_RUACCENT_WORKDIR` | model paths if there is no PATHS.txt |

This repository never downloads model weights.

## settings.json: schema version (pc-run-fixes-2 #7)

From schema version 2, `settings.json` stores only the keys you changed yourself (UI, PATCH /settings, `manage --backend`) and `settings_schema_version`. Everything else comes from the current defaults, so new defaults reach an existing install. An old file (no version — a full dump of every value) is migrated on the first API start: values that match the current defaults stop being pinned, intentional values (for example fcp/tg/LoRA = on) are kept, and the automatically written old default `qwen_deterministic: true` is cleared (it broke clone on torch 2.11). A copy of the old file is left next to it: `settings.v1.json`. `manage doctor` does not rewrite the file.
