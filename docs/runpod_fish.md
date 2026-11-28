# runpod_fish — Fish Audio Drama 3 on Runpod Serverless

Russian: [runpod_fish.ru.md](runpod_fish.ru.md).

TTS backend `runpod_fish` sends each utterance to a Runpod Serverless endpoint that runs the
Drama 3 worker (`/workspace/fish_runpod/worker`, separate repo). Synthesis happens in the cloud on a
48 GB GPU; the app pays per GPU second.

## Turning it on

1. Settings → General → “TTS backend when the API starts” → `runpod_fish`, then restart the API
   (`.\scripts\manage.ps1 restart api`). `LOCALPLAYTTS_TTS_BACKEND` in the environment wins over the setting.
2. In the Runpod panel on the same tab: **Endpoint ID**, the **key** and the **job limit**.
   * The key is written to `data/secrets/runpod_key` (or comes from `RUNPOD_API_KEY`). The UI and API never
     return it, `PATCH /api/v1/settings` refuses `runpod_api_key` / `runpod_key`, and logs never print it.
   * `LOCALPLAYTTS_RUNPOD_ENDPOINT_ID` gives the default endpoint ID.
   * `LOCALPLAYTTS_RUNPOD_TRANSPORT=mock` swaps the HTTP client for an offline fake endpoint (tests, demos).

## Settings (`settings.json`)

| key | default | meaning |
|---|---|---|
| `runpod_fish_endpoint_id` | `""` | Serverless endpoint ID |
| `runpod_fish_gpu_price_usd_per_s` | `0.000525` | flex price of the GPU pool: L40/L40S/6000 Ada (ADA_48_PRO) = $1.89/h, verified live; A40/A6000 = `0.00034` (FP8 on Ampere unverified) |
| `runpod_fish_job_limit_usd` | `1.0` | **hard** spending limit per generation job |
| `runpod_fish_idle_timeout_s` | `5` | endpoint idle timeout: billed once after the job's last request |
| `runpod_fish_boot_overhead_s` | `45` | billed boot time on a cold worker, on top of `executionTime` (measured 44–46 s on L40S/6000 Ada with a cached model, 27.11.2026) |
| `runpod_fish_cold_start_s` | `60` | extra slack added to `boot_overhead_s` by the pre-send limit check on a cold worker |
| `runpod_fish_est_gpu_s_per_char` | `0.1` | generation estimate used by the limit check |
| `runpod_fish_request_timeout_s` | `600` | Runpod `executionTimeout` per request (cut down to the remaining budget) |
| `runpod_fish_max_wait_s` | `1500` | local wait (queue + run) before the job is cancelled on Runpod |
| `runpod_fish_poll_s` | `2.0` | `/status` poll interval |
| `runpod_fish_break_mode` | `tag` | pauses: `tag` or `split` (see below) |
| `runpod_fish_split_ms` | `700` | `split`: pauses from this length become exact silence |
| `runpod_fish_stress_mode` | `strip` | stress marks: `strip` or `keep` (U+0301) |
| `runpod_fish_temperature` / `_top_p` / `_max_new_tokens` | `null` | worker / model defaults (temperature 0.7; `max_new_tokens` 0 = model cap) |

## Money and the hard limit

* Cost of a request = (`executionTime` from the Runpod response + `boot_overhead_s` if the worker was cold)
  × price. After the job's last request the idle timeout is added once. Totals go to
  `data/runpod_spend.json` (per job, per project) and to the queue log; the queue page shows a “Runpod spend” counter and the job message ends with `· Runpod ≈ $X of $limit`.
* **Before** each request the backend estimates its cost (cold start included while the worker is
  probably cold). If spent + estimate would exceed the job limit, nothing is sent: the job stops with
  “RunPod spend limit…”, the line gets that error and every remaining queued line is marked
  “not synthesized: …”. The request's `executionTimeout` is also cut to what the remaining budget buys,
  so one runaway request cannot overspend (worst case = limit + one idle timeout).
* Fatal errors (no key, wrong endpoint, 401/403/404, weights missing on the worker, server start
  timeout) stop the job the same way; per-line errors (broken reference, OOM, text too long) fail only
  that line.
* No automatic retries of paid requests.

## Voice

A character's clone (`voice_profile.reference_audio_path` + `reference_transcript`) is sent as
`reference_audio[0]` (base64) + `reference_text[0]`. A clone without a transcript is refused (Drama 3
needs it). A character without a reference gets a random voice on every line: the queue logs a warning.

## Markup → Drama 3

Drama 3 reads directions from the text itself (docs.fish.audio/features/text-to-speech/drama-3).

| our markup | Drama 3 |
|---|---|
| emotion bracket (Russian tags stay as model input; see the Russian doc) | kept verbatim |
| whisper / stage-direction bracket | kept verbatim (a direction) |
| `<whisper>…</whisper>`, `<emphasis>…</emphasis>` | same tags; nested tags are flattened (the innermost wins) |
| `instruct: "…"` | leading `[…]` |
| character / line default instruct | leading `[…]` if the line has no leading `[..]` of its own |
| `<rate:x>` / line speed | x ≥ 1.15 → `<fast>…</fast>`, x ≤ 0.87 → `<slow>…</slow>`, otherwise nothing |
| `<break:Nms>`, mode `tag` | N ≤ 300 → `[short pause]`, ≤ 1000 → `[pause]`, more → `[long pause]` |
| `<break:Nms>`, mode `split` | N ≥ `split_ms` → the line is split, the next part is a new request and exact N ms of silence is inserted locally; shorter pauses → tags |
| `...` / `…` | kept (the model voices it) |
| stress (vowel + U+0301) / RUAccent `+vowel` | `strip` (default): removed; `keep`: sent as U+0301. Drama 3 has no documented Russian stress syntax; the letter yo is never touched |
| `// note: …` | dropped |
| any other `<tag>` | dropped (never sent to the model) |

Code: `src/localplaytts/tts/fish_markup.py` (`to_drama3`), backend `src/localplaytts/tts/runpod_fish.py`.
The cache key of a line includes the converted Drama 3 text, so changing the markup re-synthesizes it.

## Audio

The worker returns 44.1 kHz WAV. The backend converts it in-process to mono PCM16 at the project rate
(24 kHz by default) with stdlib `audioop.ratecv`; no ffmpeg per line.

## API

* `PUT /api/v1/settings/runpod-key` `{"key": "…"}` / `DELETE /api/v1/settings/runpod-key` /
  `GET /api/v1/settings/runpod-key/status` → `{has_key, source}` (never the key).
* `GET /api/v1/runpod/status[?project_id=]` → endpoint, price, limit, key status, config problem,
  totals and per-job spend from the ledger. Never calls Runpod.

## Hard offline guard (tests, e2e, box runners)

**No live Runpod call from any test, ever.** `LOCALPLAYTTS_RUNPOD_OFFLINE=1` is set by
`tests/conftest.py`, by the Playwright `webServer`s (`web/playwright*.config.ts`) and by the box
runners. It does the following (`src/localplaytts/tts/runpod_guard.py`):

* `RUNPOD_*` variables are cleared by the runners, and `.env` RUNPOD keys are not loaded.
  The env key `RUNPOD_API_KEY` is ignored.
* The transport is always `MockRunpodTransport`. `api_base` is forced to `http://127.0.0.1:9/v2`,
  whatever the settings say.
* The real urllib transport refuses every non-loopback URL.
* `create_app()` and the pytest session block DNS and connections to `*.runpod.ai|io|net` in the
  process, for any HTTP client. Each attempt is recorded, and pytest **fails** the test that made one.
* `GET /api/v1/runpod/status` reports `offline` and `transport`. The Runpod e2e specs refuse to start
  unless they read `offline: true` and the mock transport.

Proof: `tests/test_runpod_offline_guard.py`.
