import { t as tu } from '@/i18n';
/** API domain types for LocalPlayTTS.
 *
 * Field names follow spec v1.1 §5 (t823u). Extra fields the UI needs are
 * marked EXT and may also appear in OpenAPI once the backend publishes it.
 */

export type MarkupSource = 'manual' | 'local' | 'xai';

export type LineStatus =
  | 'draft'
  | 'marked'
  | 'queued'
  | 'generating'
  | 'ready'
  | 'error'
  | 'stale'
  | 'idle'
  | 'pending'
  | 'cancelled'
  | 'skipped';

export type LineType = 'speech' | 'pause' | 'note' | 'stage';

export type TrackType = 'voice' | 'music' | 'sfx' | 'atmosphere' | 'master';

export type XaiMode =
  | 'format-only'
  | 'stress'
  | 'emotion'
  | 'full'
  | 'selection-only'
  | 'expand';

export type XaiRequestStatus = 'success' | 'partial' | 'error' | 'pending';

export type JobScope = 'scene' | 'line' | 'character' | 'play';

/** partial (pc-run-fixes-6 #6): finished, some lines failed (job.failed_lines). */
export type JobStatus = 'generating' | 'queued' | 'done' | 'partial' | 'error' | 'cancelled';

export type VoiceKind = 'preset' | 'cloned';

/** Stored in character.voice_profile.mode (additive). */
/** fish_design: a ready Fish Drama 3 voice (description + seed), generated via runpod_fish. */
export type VoiceMode = 'custom_voice' | 'clone' | 'voice_design' | 'fish_design';

export type VoiceGender = 'female' | 'male' | 'child' | 'other';

export interface ProjectSettings {
  default_temperature: number;
  default_top_p: number;
  default_speed: number;
  default_seed: number;
}

export interface Project {
  id: string;
  name: string;
  created_at: string;
  settings: ProjectSettings;
  xai_token_usage_total: number;
  xai_cost_total: number;
  /** EXT */
  updated_at: string;
  /** EXT */
  description: string;
  /** EXT — dashboard card */
  scene_count: number;
  /** EXT */
  character_count: number;
  /** EXT */
  scenes_done: number;
  /** EXT */
  generation_status: LineStatus;
  /** EXT 0–100 */
  generation_progress: number;
  /** EXT dashboard glyph */
  icon: 'theater' | 'skull' | 'bird' | 'masks';
  /** EXT */
  filename: string;
}

export interface Act {
  /** EXT — acts are used in the editor tree and exist in the backend schema. */
  id: string;
  project_id: string;
  title: string;
  order: number;
}

export interface Scene {
  id: string;
  project_id: string;
  title: string;
  order: number;
  /** EXT — grouping in the editor tree */
  act_id: string;
}

export interface VoiceProfile {
  voice_id?: string | null;
  name?: string;
  seed?: number;
  temperature?: number;
  top_p?: number;
  rate?: number;
  pitch?: number;
  reference_audio_path?: string | null;
  reference_transcript?: string | null;
  /** Additive: CustomVoice / Base clone / VoiceDesign. */
  mode?: VoiceMode;
  qwen_speaker?: string | null;
  voice_description?: string | null;
  /** pc-run-fixes-6: the user's own file name of the uploaded reference. */
  reference_filename?: string | null;
  /** pc-run-fixes-6: the kept original of a normalized reference (project-relative). */
  reference_original_path?: string | null;
  /** voices library B: Fish voice from the library (mode fish_design). */
  fish_voice_id?: string | null;
  voice_name?: string | null;
  backend?: string | null;
}

/** pc-run-fixes-6: one kept take of a line (params.takes, newest first). */
export interface LineTake {
  audio_path: string;
  duration_sec?: number | null;
  seed?: number | null;
  created_at?: string | null;
  mode?: string | null;
  speaker?: string | null;
  /** pc7 D6 */
  source?: 'generation' | 'cache' | 'previous' | 'import' | string | null;
  engine?: string | null;
  rate?: number | null;
  voice_name?: string | null;
  voice_ref?: string | null;
  label?: string | null;
  run?: number | null;
  /** pc-run-fixes-10 B1: «rejected» (failed the quality check, paid — kept) / «recovered» (after an API restart) */
  status?: 'rejected' | 'recovered' | string | null;
  reason?: string | null;
  asr_similarity?: number | null;
  ticket_id?: string | null;
  paid?: boolean | null;
  usd?: number | null;
  piece?: string | null;
}

export interface Character {
  id: string;
  project_id: string;
  name: string;
  voice_profile: VoiceProfile;
  default_instruct: string;
  /** EXT */
  color: string;
  /** EXT */
  description: string;
  /** EXT */
  default_emotion: string;
  /** EXT */
  line_count: number;
  avatar_path?: string | null;
  has_avatar?: boolean;
  avatar_source?: 'character' | 'voice' | null;
  avatar_url?: string | null;
}

export interface LineParams {
  temperature?: number;
  top_p?: number;
  rate?: number;
  emotion?: string;
  instruct?: string;
  /** pc-run-fixes #3b: readable reason when the synthesized take was rejected. */
  tts_error?: string;
}

export interface Line {
  id: string;
  scene_id: string;
  character_id: string | null;
  original_text: string;
  marked_text: string;
  params: LineParams;
  audio_path: string | null;
  status: LineStatus;
  seed: number | null;
  markup_source: MarkupSource;
  /** EXT */
  line_type: LineType;
  /** EXT */
  order: number;
  /** EXT seconds, from the current clip */
  duration_sec: number | null;
  /** EXT */
  note: string;
  /** EXT */
  updated_at: string | null;
}

export interface TrackClip {
  id: string;
  track_id: string;
  name: string;
  start_time: number;
  duration: number;
  volume: number;
  pan: number;
  fade_in_ms: number;
  fade_out_ms: number;
  eq_low: number;
  eq_mid: number;
  eq_high: number;
  line_id: string | null;
  audio_path?: string | null;
  color: string;
  /** D3 export-tempo view only (client side): the clip's audio is played stretched by this
   *  factor (pitch kept); start_time/duration are then already in warped timeline seconds. */
  tempo?: number | null;
  /** pc7: muted clip (timeline bulk action); not heard in playback or export */
  muted?: boolean;
  /** pc7: SFX cue data (anchor to a line, placeholder, loop, ducking, credits/license) */
  meta?: ClipMeta;
}

export interface CueAnchor {
  type?: string;
  edge?: 'start' | 'end' | 'scene';
  line_id: string | null;
  scene_id?: string;
  line_index?: number | null;
  character?: string | null;
  text?: string | null;
  offset_s: number;
  unresolved?: boolean;
}

export interface ClipMeta {
  kind?: 'sfx' | 'bed' | string;
  cue_id?: string;
  sheet?: string;
  label?: string;
  placeholder?: boolean;
  missing_file?: boolean;
  replaced_file?: string;
  anchor?: CueAnchor | null;
  until?: CueAnchor | null;
  loop?: boolean;
  duck_db?: number | null;
  duck_under?: { line_id: string | null; text?: string; character?: string; db: number; pre_s: number; post_s: number }[];
  attribution_required?: boolean;
  author?: string | null;
  gain_db?: number;
  credits?: string | null;
  license?: string | null;
  source_url?: string | null;
  file?: string | null;
  [key: string]: unknown;
}

export interface Track {
  id: string;
  project_id: string;
  type: TrackType;
  audio_path: string | null;
  volume: number;
  pan: number;
  start_time: number;
  /** EXT */
  name: string;
  /** EXT */
  character_id: string | null;
  /** EXT */
  color: string;
  /** EXT */
  muted: boolean;
  /** EXT */
  solo: boolean;
  /** EXT */
  clips: TrackClip[];
}

export interface Mix {
  id: string;
  project_id: string;
  master_volume: number;
  sample_rate: number;
  format?: 'wav' | 'flac' | 'mp3' | string;
  normalize_lufs?: number;
  ducking?: boolean;
  ducking_db?: number;
  updated_at?: string | null;
  output_path?: string | null;
  /** JSON column; mixer UI state under settings.mixer (see store/mixer.ts) */
  settings?: Record<string, unknown>;
  /** EXT (UI) */
  crossfade_ms: number;
  snap: 'beat' | 'bar' | 'none';
  zoom: number;
}

export interface XAIRequestLog {
  id: string;
  project_id: string;
  timestamp: string;
  mode: XaiMode;
  prompt_tokens: number;
  completion_tokens: number;
  /** pc-run-fixes-2 #6: prompt + completion + reasoning, as billed. */
  total_tokens?: number | null;
  estimated_cost: number | null;
  actual_cost: number | null;
  status: XaiRequestStatus;
}

export interface Voice {
  id: string;
  name: string;
  kind: VoiceKind;
  gender: VoiceGender;
  style_tags: string[];
  wave_seed: number;
}

export interface GenerationJob {
  id: string;
  project_id: string;
  project_name: string;
  scope: JobScope;
  scope_label: string;
  character_id: string | null;
  character_name: string | null;
  progress: number;
  status: JobStatus;
  eta: string | null;
  took: string | null;
  error: string | null;
}

export interface QueueLogEntry {
  time: string;
  level: 'INFO' | 'WARN' | 'ERROR';
  message: string;
}

export interface XaiSettings {
  /** UI locale; independent of TTS synthesis language. Default en. */
  ui_locale?: 'en' | 'ru' | string;
  key_configured: boolean;
  /** Always masked. The full key is never sent back by the API or stored in UI state after save. */
  key_preview: string;
  module_enabled: boolean;
  daily_budget_usd: number;
  project_budget_usd: number;
  confirm_threshold_tokens: number;
  confirm_threshold_usd: number;
  system_prompt_style: string;
  skip_confirm_below_tokens: number;
  xai_model?: string;
  xai_reasoning_effort?: 'none' | 'low' | 'medium' | 'high';
  qwen_model_size?: string;
  qwen_customvoice_path?: string;
  qwen_base_path?: string;
  qwen_voicedesign_path?: string;
  qwen_stress_lora_path?: string;
  /** pc-run-fixes #3: Qwen knobs (accelerations off by default) and the result check. */
  qwen_stress_lora_enabled?: boolean;
  qwen_fast_code_predictor?: boolean;
  qwen_talker_graph?: boolean;
  qwen_deterministic?: boolean;
  tts_validate_enabled?: boolean;
  tts_retry_attempts?: number;
  /** pc7 D9 */
  tts_short_line_check?: boolean;
  tts_short_line_context?: boolean;
  qwen_warmup_on_start?: boolean;
  /** pc-run-fixes-5 #3: garble detector (ASR tier) — shown with a time estimate. */
  tts_garble_check_enabled?: boolean;
  tts_garble_asr_model?: string;
  tts_garble_asr_python?: string;
  tts_garble_asr_device?: string;
  /** pc-run-fixes #6: backend for the next API start (env > settings.json > mock). */
  tts_backend?: string;
  tts_backend_source?: string;
  tts_backend_saved?: string;
  tts_backend_restart_required?: boolean;
  /** runpod-fish: Fish Audio Drama 3 on Runpod Serverless (the key itself is never in settings). */
  runpod_fish_endpoint_id?: string;
  runpod_fish_gpu_price_usd_per_s?: number;
  runpod_fish_job_limit_usd?: number;
  runpod_fish_prefetch?: number;
  runpod_fish_break_mode?: 'tag' | 'split';
  runpod_fish_stress_mode?: 'strip' | 'keep';
  ruaccent_workdir?: string;
  ruaccent_enabled?: boolean;
  data_dir?: string;
  xai_expand_split_long_lines?: boolean;
  xai_expand_split_max_chars?: number;
}

export interface SystemStatus {
  offline: boolean;
  gpu_name: string;
  vram_used_gb: number;
  vram_total_gb: number;
  vram_free_gb?: number | null;
  temperature_c: number | null;
  engine_version: string;
  engine_status: string;
  workers_active: number;
  disk_free_gb: number;
  disk_total_gb: number;
  available?: boolean;
  label?: string;
  backend?: string | null;
  qwen_model_size?: string | null;
  voice_mode?: string | null;
  /** pc-run-fixes-3 #3: the garble detector's ASR tier cannot run (only heuristics). */
  garble_warning?: string | null;
  device?: string | null;
  version?: string;
  gpu_label?: string;
  gpu_available?: boolean;
}

export interface XaiKeyStatus {
  has_key: boolean;
  configured: boolean;
  format_ok: boolean | null;
  verified: boolean;
  label: string;
}

export interface XaiSessionSpend {
  session_spent_usd: number;
  period: string;
  since: string;
  count: number;
  project_id?: string | null;
}

export interface GpuUnloadResult {
  available: boolean;
  label: string;
  unloaded?: boolean;
  before: { free_mib?: number | null; free_gb?: number | null; total_mib?: number | null; label?: string };
  after: { free_mib?: number | null; free_gb?: number | null; total_mib?: number | null; label?: string };
}

export interface DiffChange {
  line_no: number;
  line_id?: string;
  original: string;
  marked: string;
  accepted: boolean | null;
  summary: string;
  summary_kind: 'add' | 'replace' | 'remove';
  character_changed?: boolean;
  character_id?: string | null;
  original_character_id?: string | null;
}

export interface ProjectDetail {
  project: Project;
  acts: Act[];
  scenes: Scene[];
  characters: Character[];
  lines: Line[];
  tracks: Track[];
  mix: Mix;
}

export interface CreateProjectInput {
  name: string;
  description: string;
  text: string;
  parse_method: 'xai' | 'local';
}

export function xaiModeLabels(): Record<XaiMode, string> {
  return {
  'format-only': tu('s.546e0037ae'),
  stress: tu('s.0f92faf5f2'),
  emotion: tu('s.09ba471fba'),
  full: tu('s.c150d488c2'),
  'selection-only': tu('s.9a02e44046'),
  expand: tu('s.48af330c0e'),
};
}
