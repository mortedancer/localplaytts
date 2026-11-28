Русская версия. English: [DATA_MODEL.md](DATA_MODEL.md).

# Модель данных LocalPlayTTS

Поля из **ТЗ v1.1 §5** используются в SQLite и в JSON API под теми же именами. В SQL столбец `order` записывается как `"order"` (зарезервированное слово SQLite).

## Официальные сущности

### Project
`id`, `name`, `created_at`, `settings` (JSON-объект в API, TEXT в SQLite), `xai_token_usage_total`, `xai_cost_total`.

Добавления: `updated_at`, `deleted_at` (мягкое удаление в реестре), `session_token_usage`, `session_cost_usd`.

### Scene
`id`, `project_id`, `title`, `order`.

Добавления: `act_id`, `heading_raw`. Опциональная таблица `acts` (группировка выше сцены) — тоже добавление, в §5 её нет.

### Character
`id`, `project_id`, `name`, `voice_profile` (JSON), `default_instruct`.

`voice_profile` хранит, например: `kind`, `qwen_speaker`, `reference_audio_path`, `reference_transcript`, `seed`, `temperature`, `top_p`, `rate`, `pitch`, `language`.

Добавления: `aliases` (массив), `color`, `order`.

### Line
`id`, `scene_id`, `character_id`, `original_text`, `marked_text`, `params` (JSON), `audio_path`, `status`, `seed`, `markup_source` (`manual` | `local` | `xai`).

`params` — instruct/rate/emotion/temperature/top_p и прочие параметры генерации этой реплики.

`status` (не перечислен в ТЗ, принятые значения): `draft`, `marked`, `queued`, `generating`, `ready`, `error`, `stale`.

Добавления: `project_id`, `line_type` (`dialogue` | `stage_direction` | `heading`), `order`, `created_at`, `updated_at`, `tts_plan`.

### Track
`id`, `project_id`, `type` (`voice` | `music` | `sfx`), `audio_path`, `volume`, `pan`, `start_time`.

Добавления по «etc.»: `name`, `character_id`, `end_time`, `fade_in`, `fade_out`, `order`. Атмосфера пока кладётся в `type=sfx` (отдельного значения `atmosphere` в ТЗ нет).

### Mix
Финальные настройки микса. Принятые поля (в §5 детализация оборвана): `id`, `project_id`, `name`, `settings` (JSON: `master_volume` и т.п.), `output_path`, `created_at`, `updated_at`.

### XAIRequestLog
`id`, `project_id`, `timestamp`, `mode`, `prompt_tokens`, `completion_tokens`, `estimated_cost`, `actual_cost`, `status`.

Добавления для учёта, подтверждения, кэша и diff: `chars`, `est_tokens_in`, `est_tokens_out`, `total_tokens`, `model`, `confirmed`, `confirmed_at`, `requires_confirmation`, `confirmation_threshold`, `text_leaves_machine`, `cache_hit`, `input_hash`, `selection`, `warning`, `result`, `error`, `completed_at`.

`mode`: `format-only`, `stress`, `emotion`, `full`, `selection-only`.

`status` (принятые): `estimated`, `pending_confirm`, `sent`, `cached`, `rejected`, `error`, `accepted`, `partial`.

## Добавленные таблицы (не из §5)

- `acts` — группировка сцен по актам;
- `markup_versions` — история разметок реплики;
- `generation_jobs` — очередь TTS (прогресс, отмена);
- `tts_cache` — кэш WAV по хэшу текста и параметров (`Line.audio_path` остаётся текущим файлом);
- `xai_daily_usage` (в app.sqlite) — суточный расход для лимитов.

Каждый проект лежит в `data/projects/<id>/` (свой `meta.sqlite`, `audio/`, `cache/`, `exports/`). Реестр проектов — `data/app.sqlite`.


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
  `torch.cuda.empty_cache`, and returns free VRAM before and after (or «нет данных»).
- Line.status: `draft` | `marked` | `queued` | `generating` | `ready` | `error` | `stale`.
- Mix official fields: `master_volume`, `normalize_lufs` (default -16), `sample_rate`,
  `format` (wav/flac/mp3), `ducking`, `ducking_db`.
- xAI model default: `grok-4.3-latest` (alias of `grok-4.3`). Prices are stored in
  config from https://docs.x.ai/developers/pricing (retrieved 2026-11-27), not a
  placeholder. Estimator applies the 200k prompt tier to the whole request, bills
  cached tokens at the cached rate and reasoning tokens at the output rate.
  Setting `xai_reasoning_effort` defaults to `low` (`none`/`medium`/`high` allowed).
  Markup requests use structured JSON (`response_format.json_schema`).
