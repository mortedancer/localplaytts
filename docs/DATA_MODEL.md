# LocalPlayTTS data model

Russian: [DATA_MODEL.ru.md](DATA_MODEL.ru.md).

Fields from **spec v1.1 §5** are used in SQLite and in the JSON API under the same names. In SQL the `order` column is written as `"order"` (a reserved SQLite word).

## Official entities

### Project
`id`, `name`, `created_at`, `settings` (a JSON object in the API, TEXT in SQLite), `xai_token_usage_total`, `xai_cost_total`.

Additions: `updated_at`, `deleted_at` (soft delete in the registry), `session_token_usage`, `session_cost_usd`.

### Scene
`id`, `project_id`, `title`, `order`.

Additions: `act_id`, `heading_raw`. The optional `acts` table (a grouping above the scene) is also an addition; it is not in §5.

### Character
`id`, `project_id`, `name`, `voice_profile` (JSON), `default_instruct`.

`voice_profile` stores, for example: `kind`, `qwen_speaker`, `reference_audio_path`, `reference_transcript`, `seed`, `temperature`, `top_p`, `rate`, `pitch`, `language`.

Additions: `aliases` (array), `color`, `order`.

### Line
`id`, `scene_id`, `character_id`, `original_text`, `marked_text`, `params` (JSON), `audio_path`, `status`, `seed`, `markup_source` (`manual` | `local` | `xai`).

`params` holds instruct/rate/emotion/temperature/top_p and other generation parameters for this line.

`status` (not listed in the spec; accepted values): `draft`, `marked`, `queued`, `generating`, `ready`, `error`, `stale`.

Additions: `project_id`, `line_type` (`dialogue` | `stage_direction` | `heading`), `order`, `created_at`, `updated_at`, `tts_plan`.

### Track
`id`, `project_id`, `type` (`voice` | `music` | `sfx`), `audio_path`, `volume`, `pan`, `start_time`.

Additions under “etc.”: `name`, `character_id`, `end_time`, `fade_in`, `fade_out`, `order`. Atmosphere is stored as `type=sfx` for now (the spec has no `atmosphere` value).

### Mix
Final mix settings. Accepted fields (the §5 detail was cut off): `id`, `project_id`, `name`, `settings` (JSON: `master_volume` and so on), `output_path`, `created_at`, `updated_at`.

### XAIRequestLog
`id`, `project_id`, `timestamp`, `mode`, `prompt_tokens`, `completion_tokens`, `estimated_cost`, `actual_cost`, `status`.

Additions for accounting, confirmation, cache, and diff: `chars`, `est_tokens_in`, `est_tokens_out`, `total_tokens`, `model`, `confirmed`, `confirmed_at`, `requires_confirmation`, `confirmation_threshold`, `text_leaves_machine`, `cache_hit`, `input_hash`, `selection`, `warning`, `result`, `error`, `completed_at`.

`mode`: `format-only`, `stress`, `emotion`, `full`, `selection-only`.

`status` (accepted): `estimated`, `pending_confirm`, `sent`, `cached`, `rejected`, `error`, `accepted`, `partial`.

## Added tables (not from §5)

- `acts` — grouping of scenes into acts;
- `markup_versions` — history of a line's markup;
- `generation_jobs` — the TTS queue (progress, cancel);
- `tts_cache` — WAV cache keyed by a hash of the text and parameters (`Line.audio_path` remains the current file);
- `xai_daily_usage` (in app.sqlite) — daily spend for limits.

Each project lives in `data/projects/<id>/` (its own `meta.sqlite`, `audio/`, `cache/`, `exports/`). The project registry is `data/app.sqlite`.

## Stage 2 additions (voice modes, GPU, xAI grok-4.3)

- `Character.voice_profile` is a JSON object. Additive field `mode` is one of
  `custom_voice` | `clone` | `voice_design`. Clone also uses `reference_audio_path`
  and `reference_transcript`; VoiceDesign uses `voice_description`; CustomVoice uses
  `qwen_speaker`. Only one TTS weight set is kept in memory; switching mode unloads
  the previous model first.
- Default Qwen size is 1.7B. Local directories (editable in settings/config/env):
  CustomVoice, Base, VoiceDesign, stress LoRA
  (`adapter.json` or `adapter_config.json` + `adapter.safetensors`), RUAccent workdir.
  Missing path → clear error, no download, no crash.
- `POST /api/v1/system/gpu/unload` unloads the model, runs `gc` and
  `torch.cuda.empty_cache`, and returns free VRAM before and after (or “no data”).
- Line.status: `draft` | `marked` | `queued` | `generating` | `ready` | `error` | `stale`.
- Mix official fields: `master_volume`, `normalize_lufs` (default -16), `sample_rate`,
  `format` (wav/flac/mp3), `ducking`, `ducking_db`.
- xAI model default: `grok-4.3-latest` (alias of `grok-4.3`). Prices are stored in
  config from https://docs.x.ai/developers/pricing (retrieved 2026-11-27), not a
  placeholder. Estimator applies the 200k prompt tier to the whole request, bills
  cached tokens at the cached rate and reasoning tokens at the output rate.
  Setting `xai_reasoning_effort` defaults to `low` (`none`/`medium`/`high` allowed).
  Markup requests use structured JSON (`response_format.json_schema`).
