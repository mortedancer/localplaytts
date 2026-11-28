/** Auto-generated from docs/openapi.json by `npm run gen:api`. Do not edit by hand. */
/* eslint-disable */

export interface AutoStressRequest {
  "line_ids"?: Array<string> | null;
  "as_acute"?: boolean;
}

export interface Body_import_project_zip_api_v1_projects_import_post {
  "file": string;
}

export interface Body_import_script_api_v1_projects__project_id__import_post {
  "text"?: string | null;
  "fmt"?: string;
  "file"?: string | null;
  "mode"?: string;
  "after_scene_id"?: string | null;
  "confirm_replace"?: string | null;
}

export interface Body_import_sfx_cues_api_v1_projects__project_id__sfx_import_post {
  "file": string;
  "scene_id"?: string | null;
  "files_dir"?: string | null;
}

export interface Body_parse_preview_api_v1_projects__project_id__parse_preview_post {
  "text"?: string | null;
  "fmt"?: string;
  "file"?: string | null;
}

export interface Body_parse_preview_standalone_api_v1_parse_preview_post {
  "text"?: string | null;
  "fmt"?: string;
  "file"?: string | null;
}

export interface Body_replace_cue_file_api_v1_projects__project_id__clips__clip_id__cue_file_post {
  "file": string;
}

export interface Body_upload_character_reference_api_v1_projects__project_id__characters__character_id__reference_post {
  "file": string;
  "transcript"?: string | null;
  "normalize"?: boolean | null;
  "trim_start"?: number | null;
  "trim_end"?: number | null;
  "trim_auto"?: boolean | null;
}

export interface Body_upload_track_clip_api_v1_projects__project_id__tracks__track_id__clips_upload_post {
  "file": string;
  "start_time"?: number | null;
}

export interface Body_ve_import_api_v1_voice_editor_import_post {
  "file": string;
}

export interface CharacterCreate {
  "name": string;
  "voice_profile"?: {
  [key: string]: unknown;
};
  "default_instruct"?: string | null;
  "aliases"?: Array<string> | null;
  "color"?: string | null;
  "order"?: number | null;
}

export interface CharacterOut {
  "id": string;
  "project_id": string;
  "name": string;
  "voice_profile"?: {
  [key: string]: unknown;
};
  "default_instruct"?: string | null;
  "aliases"?: Array<string> | null;
  "color"?: string | null;
  "order"?: number | null;
  [key: string]: unknown;
}

export interface CharacterPatch {
  "name"?: string | null;
  "voice_profile"?: {
  [key: string]: unknown;
} | null;
  "default_instruct"?: string | null;
  "aliases"?: Array<string> | null;
  "color"?: string | null;
  "order"?: number | null;
}

export interface ClipCreate {
  "track_id"?: string | null;
  "name"?: string | null;
  "start_time"?: number;
  "duration"?: number | null;
  "volume"?: number;
  "pan"?: number;
  "fade_in_ms"?: number;
  "fade_out_ms"?: number;
  "line_id"?: string | null;
  "audio_path"?: string | null;
  "color"?: string | null;
  "order"?: number | null;
}

export interface ClipPatch {
  "track_id"?: string | null;
  "name"?: string | null;
  "start_time"?: number | null;
  "duration"?: number | null;
  "volume"?: number | null;
  "pan"?: number | null;
  "fade_in_ms"?: number | null;
  "fade_out_ms"?: number | null;
  "line_id"?: string | null;
  "audio_path"?: string | null;
  "color"?: string | null;
  "order"?: number | null;
  "muted"?: boolean | null;
  "meta"?: {
  [key: string]: unknown;
} | null;
}

export interface CopyReferenceBody {
  "project_id": string;
  "character_id": string;
}

export interface FishAssignBody {
  "voice_id": string;
}

export interface FishImportBody {
  "folder"?: string | null;
}

export interface GenerateRequest {
  "scope"?: string;
  "target_ids"?: Array<string>;
  "force"?: boolean;
  "require_voice"?: boolean;
  "confirm_token"?: string | null;
}

export interface HTTPValidationError {
  "detail"?: Array<ValidationError>;
}

export interface KeyBody {
  "key": string;
}

export interface LineCreate {
  "scene_id": string;
  "character_id"?: string | null;
  "original_text": string;
  "marked_text"?: string | null;
  "params"?: {
  [key: string]: unknown;
};
  "audio_path"?: string | null;
  "status"?: string;
  "seed"?: number | null;
  "markup_source"?: string;
  "line_type"?: string;
  "order"?: number | null;
}

export interface LineMerge {
  "line_ids": Array<string>;
}

export interface LineOut {
  "id": string;
  "scene_id": string;
  "character_id"?: string | null;
  "original_text": string;
  "marked_text": string;
  "params"?: {
  [key: string]: unknown;
};
  "audio_path"?: string | null;
  "status"?: string;
  "seed"?: number | null;
  "markup_source"?: string;
  "line_type"?: string | null;
  "order"?: number | null;
  "tempo"?: number | null;
  [key: string]: unknown;
}

export interface LinePatch {
  "scene_id"?: string | null;
  "character_id"?: string | null;
  "original_text"?: string | null;
  "marked_text"?: string | null;
  "params"?: {
  [key: string]: unknown;
} | null;
  "audio_path"?: string | null;
  "status"?: string | null;
  "seed"?: number | null;
  "markup_source"?: string | null;
  "line_type"?: string | null;
  "order"?: number | null;
}

export interface LineSplit {
  "offset": number;
}

export interface MarkupPut {
  "marked_text": string;
  "markup_source"?: string;
  "params"?: {
  [key: string]: unknown;
} | null;
}

export interface MixOut {
  "id": string;
  "project_id": string;
  "master_volume"?: number;
  "normalize_lufs"?: number;
  "sample_rate"?: number;
  "format"?: string;
  "ducking"?: boolean;
  "ducking_db"?: number;
  "updated_at"?: string | null;
  "name"?: string | null;
  "settings"?: {
  [key: string]: unknown;
};
  "output_path"?: string | null;
  "created_at"?: string | null;
  [key: string]: unknown;
}

export interface MixPatch {
  "name"?: string | null;
  "settings"?: {
  [key: string]: unknown;
} | null;
  "output_path"?: string | null;
  "id"?: string | null;
  "master_volume"?: number | null;
  "normalize_lufs"?: number | null;
  "sample_rate"?: number | null;
  "format"?: string | null;
  "ducking"?: boolean | null;
  "ducking_db"?: number | null;
}

export interface PinTakeBody {
  "preview"?: string | null;
  "line_id"?: string | null;
  "audio_path"?: string | null;
  "text"?: string | null;
}

export interface PreviewBody {
  "speaker"?: string | null;
  "text"?: string | null;
  "temperature"?: number | null;
  "top_p"?: number | null;
  "seed"?: number | null;
  "mode"?: string | null;
  "voice_description"?: string | null;
  "instruct"?: string | null;
  "project_id"?: string | null;
  "character_id"?: string | null;
  "backend"?: string | null;
  "fish_voice_id"?: string | null;
}

export interface ProjectCreate {
  "name": string;
  "settings"?: {
  [key: string]: unknown;
};
}

export interface ProjectOut {
  "id": string;
  "name": string;
  "created_at": string;
  "settings"?: {
  [key: string]: unknown;
};
  "xai_token_usage_total"?: number;
  "xai_cost_total"?: number;
  "updated_at"?: string | null;
  "deleted_at"?: string | null;
  [key: string]: unknown;
}

export interface ProjectPatch {
  "name"?: string | null;
  "settings"?: {
  [key: string]: unknown;
} | null;
}

export interface RecheckBody {
  "scene_id"?: string | null;
  "line_ids"?: Array<string> | null;
}

export interface RelayoutBody {
  "gap_sec"?: number;
}

export interface RunpodSettleBody {
  "charged_usd"?: number;
}

export interface SceneCreate {
  "title": string;
  "order"?: number | null;
  "act_id"?: string | null;
  "heading_raw"?: string | null;
}

export interface SceneOut {
  "id": string;
  "project_id": string;
  "title": string;
  "order": number;
  "act_id"?: string | null;
  "heading_raw"?: string | null;
  "tempo"?: number | null;
  [key: string]: unknown;
}

export interface ScenePatch {
  "title"?: string | null;
  "order"?: number | null;
  "act_id"?: string | null;
  "heading_raw"?: string | null;
}

export interface SelectTakeBody {
  "audio_path": string;
}

export interface TakeLabelBody {
  "audio_path": string;
  "label"?: string | null;
}

export interface TrackClipOut {
  "id": string;
  "project_id": string;
  "track_id": string;
  "name"?: string | null;
  "start_time"?: number;
  "duration"?: number | null;
  "volume"?: number;
  "pan"?: number;
  "fade_in_ms"?: number;
  "fade_out_ms"?: number;
  "line_id"?: string | null;
  "audio_path"?: string | null;
  "color"?: string | null;
  "order"?: number | null;
  "muted"?: boolean;
  "meta"?: {
  [key: string]: unknown;
};
  [key: string]: unknown;
}

export interface TrackCreate {
  "type": string;
  "audio_path"?: string | null;
  "volume"?: number;
  "pan"?: number;
  "start_time"?: number;
  "name"?: string | null;
  "character_id"?: string | null;
  "end_time"?: number | null;
  "fade_in"?: number;
  "fade_out"?: number;
  "order"?: number | null;
  "muted"?: boolean;
  "solo"?: boolean;
  "color"?: string | null;
}

export interface TrackOut {
  "id": string;
  "project_id": string;
  "type": string;
  "audio_path"?: string | null;
  "volume"?: number;
  "pan"?: number;
  "start_time"?: number;
  "name"?: string | null;
  "character_id"?: string | null;
  "end_time"?: number | null;
  "fade_in"?: number | null;
  "fade_out"?: number | null;
  "order"?: number | null;
  "muted"?: boolean;
  "solo"?: boolean;
  "color"?: string | null;
  "clips"?: Array<TrackClipOut> | null;
  [key: string]: unknown;
}

export interface TrackPatch {
  "type"?: string | null;
  "audio_path"?: string | null;
  "volume"?: number | null;
  "pan"?: number | null;
  "start_time"?: number | null;
  "name"?: string | null;
  "character_id"?: string | null;
  "end_time"?: number | null;
  "fade_in"?: number | null;
  "fade_out"?: number | null;
  "order"?: number | null;
  "muted"?: boolean | null;
  "solo"?: boolean | null;
  "color"?: string | null;
}

export interface ValidationError {
  "loc": Array<string | number>;
  "msg": string;
  "type": string;
  "input"?: unknown;
  "ctx"?: Record<string, unknown>;
}

export interface WarmupBody {
  "mode"?: string | null;
}

export interface XAIAcceptRequest {
  "mode"?: string;
  "line_ids"?: Array<string> | null;
}

export interface XAIEstimateRequest {
  "mode": string;
  "text"?: string | null;
  "line_ids"?: Array<string> | null;
  "confirm"?: boolean;
}

export interface XAIPreviewEstimateRequest {
  "mode"?: string;
  "text"?: string;
  "fmt"?: string;
}

export interface XAIRequestLogOut {
  "id": string;
  "project_id": string;
  "timestamp": string;
  "mode": string;
  "prompt_tokens"?: number | null;
  "completion_tokens"?: number | null;
  "total_tokens"?: number | null;
  "estimated_cost"?: number | null;
  "actual_cost"?: number | null;
  "status": string;
  [key: string]: unknown;
}

export interface XAIRetryRequest {
  "confirm"?: boolean;
}

export interface XAISettleRequest {
  "charged_usd"?: number;
}

export const OPENAPI_PATHS = [
  "/api/v1/demo/cherry-orchard",
  "/api/v1/health",
  "/api/v1/jobs",
  "/api/v1/jobs/{job_id}",
  "/api/v1/jobs/{job_id}/cancel",
  "/api/v1/jobs/{job_id}/retry",
  "/api/v1/parse-preview",
  "/api/v1/projects",
  "/api/v1/projects/import",
  "/api/v1/projects/{project_id}",
  "/api/v1/projects/{project_id}/acts",
  "/api/v1/projects/{project_id}/characters",
  "/api/v1/projects/{project_id}/characters/{character_id}",
  "/api/v1/projects/{project_id}/characters/{character_id}/fish-voice",
  "/api/v1/projects/{project_id}/characters/{character_id}/pin-take",
  "/api/v1/projects/{project_id}/characters/{character_id}/reference",
  "/api/v1/projects/{project_id}/characters/{character_id}/reference/check",
  "/api/v1/projects/{project_id}/characters/{character_id}/reference/copy-from",
  "/api/v1/projects/{project_id}/characters/{character_id}/reference/denoise",
  "/api/v1/projects/{project_id}/characters/{character_id}/reference/normalize",
  "/api/v1/projects/{project_id}/characters/{character_id}/reference/restore-original",
  "/api/v1/projects/{project_id}/clips",
  "/api/v1/projects/{project_id}/clips/{clip_id}",
  "/api/v1/projects/{project_id}/clips/{clip_id}/audio",
  "/api/v1/projects/{project_id}/clips/{clip_id}/cue-file",
  "/api/v1/projects/{project_id}/export",
  "/api/v1/projects/{project_id}/export/audio",
  "/api/v1/projects/{project_id}/export/marked-text",
  "/api/v1/projects/{project_id}/export/timecodes",
  "/api/v1/projects/{project_id}/generate",
  "/api/v1/projects/{project_id}/generate/estimate",
  "/api/v1/projects/{project_id}/import",
  "/api/v1/projects/{project_id}/jobs",
  "/api/v1/projects/{project_id}/lines",
  "/api/v1/projects/{project_id}/lines/merge",
  "/api/v1/projects/{project_id}/lines/{line_id}",
  "/api/v1/projects/{project_id}/lines/{line_id}/audio",
  "/api/v1/projects/{project_id}/lines/{line_id}/markup",
  "/api/v1/projects/{project_id}/lines/{line_id}/markup/history",
  "/api/v1/projects/{project_id}/lines/{line_id}/markup/parse",
  "/api/v1/projects/{project_id}/lines/{line_id}/split",
  "/api/v1/projects/{project_id}/lines/{line_id}/takes",
  "/api/v1/projects/{project_id}/lines/{line_id}/takes/audio",
  "/api/v1/projects/{project_id}/lines/{line_id}/takes/select",
  "/api/v1/projects/{project_id}/markup/auto-stress",
  "/api/v1/projects/{project_id}/mixes",
  "/api/v1/projects/{project_id}/mixes/render",
  "/api/v1/projects/{project_id}/parse-preview",
  "/api/v1/projects/{project_id}/recheck",
  "/api/v1/projects/{project_id}/restore",
  "/api/v1/projects/{project_id}/scenes",
  "/api/v1/projects/{project_id}/scenes/{scene_id}",
  "/api/v1/projects/{project_id}/sfx/credits",
  "/api/v1/projects/{project_id}/sfx/import",
  "/api/v1/projects/{project_id}/tempo",
  "/api/v1/projects/{project_id}/tracks",
  "/api/v1/projects/{project_id}/tracks/relayout",
  "/api/v1/projects/{project_id}/tracks/{track_id}",
  "/api/v1/projects/{project_id}/tracks/{track_id}/clips",
  "/api/v1/projects/{project_id}/tracks/{track_id}/clips/upload",
  "/api/v1/projects/{project_id}/voice-check",
  "/api/v1/projects/{project_id}/xai/estimate",
  "/api/v1/projects/{project_id}/xai/logs",
  "/api/v1/projects/{project_id}/xai/logs.csv",
  "/api/v1/projects/{project_id}/xai/requests",
  "/api/v1/projects/{project_id}/xai/tickets",
  "/api/v1/projects/{project_id}/xai/usage",
  "/api/v1/queue/journal",
  "/api/v1/queue/pause",
  "/api/v1/queue/resume",
  "/api/v1/queue/state",
  "/api/v1/runpod/reconcile",
  "/api/v1/runpod/results",
  "/api/v1/runpod/status",
  "/api/v1/runpod/tickets",
  "/api/v1/runpod/tickets/{ticket_id}",
  "/api/v1/runpod/tickets/{ticket_id}/reprocess",
  "/api/v1/runpod/tickets/{ticket_id}/settle",
  "/api/v1/settings",
  "/api/v1/settings/runpod-key",
  "/api/v1/settings/runpod-key/status",
  "/api/v1/settings/xai-key",
  "/api/v1/settings/xai-key/status",
  "/api/v1/system/gpu",
  "/api/v1/system/gpu/unload",
  "/api/v1/system/status",
  "/api/v1/tts/capabilities",
  "/api/v1/tts/engine",
  "/api/v1/tts/preview",
  "/api/v1/tts/preview/{name}",
  "/api/v1/tts/previews",
  "/api/v1/tts/previews/stats",
  "/api/v1/tts/voices",
  "/api/v1/tts/warmup",
  "/api/v1/voice-editor/batches",
  "/api/v1/voice-editor/batches/estimate",
  "/api/v1/voice-editor/batches/{batch_id}",
  "/api/v1/voice-editor/batches/{batch_id}/cancel",
  "/api/v1/voice-editor/drafts",
  "/api/v1/voice-editor/drafts/delete",
  "/api/v1/voice-editor/drafts/{draft_id}/audio",
  "/api/v1/voice-editor/estimate",
  "/api/v1/voice-editor/import",
  "/api/v1/voice-editor/voices",
  "/api/v1/voice-editor/voices/{voice_id}",
  "/api/v1/voice-editor/voices/{voice_id}/anchor",
  "/api/v1/voice-editor/voices/{voice_id}/assign",
  "/api/v1/voice-editor/voices/{voice_id}/duplicate",
  "/api/v1/voice-editor/voices/{voice_id}/export",
  "/api/v1/voice-editor/voices/{voice_id}/rollback",
  "/api/v1/voices/fish",
  "/api/v1/voices/fish/import",
  "/api/v1/voices/fish/{voice_id}/sample",
  "/api/v1/xai/estimate-preview",
  "/api/v1/xai/requests/{request_id}",
  "/api/v1/xai/requests/{request_id}/accept",
  "/api/v1/xai/requests/{request_id}/check",
  "/api/v1/xai/requests/{request_id}/confirm",
  "/api/v1/xai/requests/{request_id}/reject",
  "/api/v1/xai/requests/{request_id}/reparse",
  "/api/v1/xai/requests/{request_id}/retry",
  "/api/v1/xai/requests/{request_id}/settle",
  "/api/v1/xai/session",
] as const;

export const OPENAPI_TITLE = "ПьесаОзвучка (LocalPlayTTS)";
export const OPENAPI_VERSION = "0.1.0";
