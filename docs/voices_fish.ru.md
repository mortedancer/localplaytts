Русская версия. English: [voices_fish.md](voices_fish.md).

# Ready-made Fish voices (runpod_fish · Drama 3)

A Fish voice is **a description and a seed**. Drama 3 without a reference picks a new timbre
for every request. With a fixed `seed` and the same description in a leading `[…]` tag, the
voice can be repeated. Assigning a Fish voice to a character (Voices library →
«Назначить») sets its profile to `mode: fish_design, backend: runpod_fish`. From then on,
**that character's lines are generated through runpod_fish**, even when the main TTS backend in
Settings is Qwen or mock. The spend hard limit and `data/runpod_spend.json` apply as for a
normal runpod job.

## Two kinds of voice

* **design**: description tag + seed. Each line is synthesized from the description. Mode
  `fish_design`.
* **anchored**: the Drama 3 recipe. *description + seed → take A; take A is pinned as
  `reference_audio` + `reference_text`; every line then comes from it.* Assigning an anchored
  voice copies its take into the character's reference and sets
  `mode: clone, backend: runpod_fish`, plus the transcript, seed and sampling. A preview of an
  anchored voice sends the reference and transcript, without the description tag.

## Folders (both sets are imported)

`voices_fish_dirs` (`;`-separated), default `<data>/voices_fish;<data>/voice_candidates`. On
the box these are `/workspace/drama/voices_fish/` and `/workspace/drama/voice_candidates/`.
Three formats are recognized:

| file | set | id | voice |
|---|---|---|---|
| `candidates.json` | A (`voice_candidates/`) | `vc-<key>` | `voice_design.text` → leading `[…]` = tag; `seed`; numeric `sampling`; `pinned_reference.file` + `transcript` → anchored; `file` → free sample |
| `voices.json` (array) | B (`voices_fish/`) | `vf-<name>` | `anchor.tag`/`seed`/`text`/`file` → anchored; first `.mp3` in `sample_files` → sample |
| any `*.json` with `"format": "localplaytts.fish_voices/1"` | generic | `id` or name | see below |

**Safety:**
* Any other JSON is ignored, including specs, scripts and bare lists without the format key.
  So are files > 2 MB and all non-JSON files (`*.py`, `*.sh`, …).
* Only these fields are read: name/description/tag/seed/sampling/transcript/files. Model,
  endpoint and backend fields are dropped, so no endpoint id or key reaches the library.
* Referenced files must lie inside the folder. Missing files or files outside it (`../…`)
  reject the voice with an error.
* Files are copied into `<data>/voice_library/<id>/ref.wav|sample.mp3`.
* A free sample is served at `GET /api/v1/voices/fish/{id}/sample` (library «Образец», no
  synthesis).

## «Закрепить дубль как голос» (pin a take)

`POST /api/v1/projects/{pid}/characters/{cid}/pin-take` with `{"preview": "<name>"}` (a take
from the comparison strip) or `{"line_id": "…", "audio_path": "…"}` (a generated take; editor →
line details).
* The take must be 3–15 s long. The transcript is the spoken text with markup removed.
* The take becomes the reference. The character switches to `clone` on `runpod_fish` with the
  take's seed.
* The previous reference is kept as `<cid>.orig.<sha>.wav`, together with its transcript and
  routing (`reference_backup_reason: "replaced"`). «Вернуть прежний образец» restores all of
  them. The same backup is made by copy-from and by assigning an anchored voice.

## Generic format

```json
{
  "format": "localplaytts.fish_voices/1",
  "voices": [
    {
      "id": "fish-anna-warm",
      "name": "Анна — тёплая",
      "description": "молодая женщина, тёплый низкий голос, говорит спокойно и мягко",
      "seed": 1201,
      "sampling": {"temperature": 0.7, "top_p": 0.8},
      "gender": "female",
      "tags": ["тёплый"],
      "sample_text": "optional phrase for «Прослушать»"
    }
  ]
}
```

| field | required | meaning |
|---|---|---|
| `name` | yes | shown in the library |
| `description` | yes | voice description (≤ 400 chars), sent as the leading `[…]` tag of every request |
| `seed` | yes | integer; it fixes the timbre (masked to 31 bits) |
| `sampling.temperature`, `sampling.top_p` | no | 0.1–1.0; otherwise the runpod settings apply |
| `id` | no | stable key for re-imports; by default it is derived from `name` (transliterated) |
| `gender`, `tags`, `sample_text`, `notes` | no | shown in the library or used for preview |

The `format` key is required. Example: `tests/fixtures/voices_fish/sample_voices.json`. Set
fixtures: `tests/fixtures/voice_sets/`.

## Import (idempotent)

* **Automatically** at API start, when the folder exists.
* **UI:** Голоса → «Импортировать голоса Fish».
* **API:** `POST /api/v1/voices/fish/import` with `{"folder": "…"}` (optional; all configured folders when empty).
* **List:** `GET /api/v1/voices/fish`.

Re-importing with the same `id` and the same params changes nothing (`unchanged`). The same
`id` with other params counts as `updated`. Voices are never duplicated. A voice removed from
the folder stays in the library, because characters may still use it. Invalid entries are
reported in `errors` and skipped.

## Preview (`POST /api/v1/tts/preview`)

`{"backend": "runpod_fish", "voice_description": "…", "seed": 1201, "temperature": 0.7, "top_p": 0.8, "text": "…"}`
or `{"fish_voice_id": "fish-anna-warm", "text": "…"}`.

* **Text:** the character's line or your own text (default: the standard comparison phrase).
* **Budget:** previews count in the ledger under the day entry `preview-YYYYMMDD` (Europe/Moscow).
  They are capped by the same hard limit `runpod_fish_job_limit_usd` (per day for previews).
  Over the limit, the endpoint returns 402.
* **Cache:** an identical request (backend, mode, voice, reference, seed, sampling, text) is served from
  `data/previews/` and is never paid twice. This holds for all backends. The cache is LRU, capped
  by `preview_cache_max_mb` (200) and `preview_cache_max_files` (400). Stats:
  `GET /api/v1/tts/previews/stats`. Cleanup: `DELETE /api/v1/tts/previews` (library → «Очистить
  кэш»). Names are server-generated (`[A-Za-z0-9_-]`); speaker names are sanitized, so `..`,
  `/` and `\\` cannot escape the folder.

Tests use only `MockRunpodTransport` (`LOCALPLAYTTS_RUNPOD_TRANSPORT=mock`); there are no live calls.

## Cold start (Qwen)

`GET /api/v1/tts/engine` returns `{state: idle|loading|ready|error, mode, elapsed_s}`.
`POST /api/v1/tts/warmup` loads a mode in the background. The API warms up `custom_voice` at
start (`qwen_warmup_on_start`), and the library warms it up when opened. While a preview runs,
the UI shows «Загружаю модель… N с» or «Готовлю… N с».
