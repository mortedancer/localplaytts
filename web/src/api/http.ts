import { t as tu, getLocale, LOCALE_HEADER } from '@/i18n';
import type { DramaApi } from './client';
import type {
  Character,
  CreateProjectInput,
  DiffChange,
  GenerationJob,
  GpuUnloadResult,
  Line,
  Mix,
  Project,
  ProjectDetail,
  Track,
  TrackClip,
  Voice,
  VoiceMode,
  XAIRequestLog,
  XaiMode,
  XaiSettings,
  SystemStatus,
  XaiKeyStatus,
  XaiSessionSpend,
} from '@/types/models';
import type { CostEstimate } from '@/lib/xai-cost';

const noData = () => tu('s.fdc64e6ca7');

function summarize(original: string, proposed: string): string {
  const a = original.trim();
  const b = proposed.trim();
  if (a === b) return tu('s.12f83dc080');
  if (!a && b) return b.slice(0, 80);
  if (a && !b) return tu('s.72a8540f3c');
  return tu('s.bac6f4a405');
}

function normStatus(raw: string | undefined | null): Line['status'] {
  const s = (raw || 'draft').toLowerCase();
  if (s === 'pending' || s === 'idle') return 'draft';
  if (s === 'cancelled') return 'error';
  return s as Line['status'];
}

function normProject(p: Record<string, unknown>): Project {
  return {
    id: String(p.id),
    name: String(p.name ?? ''),
    created_at: String(p.created_at ?? ''),
    updated_at: String(p.updated_at ?? p.created_at ?? ''),
    settings: (p.settings as Project['settings']) ?? {},
    xai_token_usage_total: Number(p.xai_token_usage_total ?? 0),
    xai_cost_total: Number(p.xai_cost_total ?? 0),
    description: String(p.description ?? ''),
    scene_count: Number(p.scene_count ?? 0),
    character_count: Number(p.character_count ?? 0),
    scenes_done: Number(p.scenes_done ?? 0),
    generation_status: normStatus(String(p.generation_status ?? 'draft')),
    generation_progress: Number(p.generation_progress ?? 0),
    icon: (p.icon as Project['icon']) ?? 'masks',
    filename: String(p.filename ?? `${p.name ?? 'project'}.lptts`),
  };
}


function normCharacter(c: Record<string, unknown>, projectId: string): Character {
  const rawVp = c.voice_profile;
  const voice_profile = (typeof rawVp === 'string' ? JSON.parse(rawVp || '{}') : rawVp) as Character['voice_profile'] || {};
  return {
    id: String(c.id),
    project_id: String(c.project_id ?? projectId),
    name: String(c.name ?? ''),
    voice_profile: voice_profile ?? {},
    default_instruct: String(c.default_instruct ?? ''),
    color: String(c.color ?? '#a78bfa'),
    description: String(c.description ?? ''),
    default_emotion: String(c.default_emotion ?? ''),
    line_count: Number(c.line_count ?? 0),
    avatar_path: (c.avatar_path as string | null) ?? null,
    has_avatar: Boolean(c.has_avatar),
    avatar_source: (c.avatar_source as Character['avatar_source']) ?? null,
    avatar_url: (c.avatar_url as string | null) ?? null,
  };
}

function normLine(l: Record<string, unknown>): Line {
  const typ = String(l.line_type ?? 'dialogue');
  const mapped =
    typ === 'dialogue' ? 'speech' : typ === 'stage_direction' ? 'stage' : typ === 'heading' ? 'note' : typ;
  return {
    id: String(l.id),
    scene_id: String(l.scene_id),
    character_id: (l.character_id as string | null) ?? null,
    original_text: String(l.original_text ?? ''),
    marked_text: String(l.marked_text ?? ''),
    params: (l.params as Line['params']) ?? {},
    audio_path: (l.audio_path as string | null) ?? null,
    status: normStatus(String(l.status ?? 'draft')),
    seed: (l.seed as number | null) ?? null,
    markup_source: (l.markup_source as Line['markup_source']) ?? 'manual',
    line_type: mapped as Line['line_type'],
    order: Number(l.order ?? 0),
    duration_sec: l.duration_sec == null ? null : Number(l.duration_sec),
    note: String(l.note ?? ''),
    updated_at: (l.updated_at as string | null) ?? null,
  } as Line;
}

function defaultMix(projectId: string): Mix {
  return {
    id: `mix-${projectId}`,
    project_id: projectId,
    master_volume: 1,
    sample_rate: 24000,
    format: 'wav',
    normalize_lufs: -16,
    ducking: false,
    ducking_db: -9,
    crossfade_ms: 40,
    snap: 'none',
    zoom: 100,
  };
}

function normMix(m: Record<string, unknown> | undefined, projectId: string): Mix {
  if (!m) return defaultMix(projectId);
  return {
    ...defaultMix(projectId),
    id: String(m.id ?? `mix-${projectId}`),
    project_id: String(m.project_id ?? projectId),
    master_volume: Number(m.master_volume ?? 1),
    sample_rate: Number(m.sample_rate ?? 24000),
    format: (m.format as Mix['format']) ?? 'wav',
    normalize_lufs: Number(m.normalize_lufs ?? -16),
    ducking: Boolean(m.ducking),
    ducking_db: Number(m.ducking_db ?? -9),
    output_path: (m.output_path as string | null) ?? null,
    updated_at: (m.updated_at as string | null) ?? null,
    settings: (m.settings as Record<string, unknown>) ?? {},
  };
}


function normClip(c: Record<string, unknown>, trackId: string): TrackClip {
  return {
    id: String(c.id),
    track_id: String(c.track_id ?? trackId),
    name: String(c.name ?? ''),
    start_time: Number(c.start_time ?? 0),
    duration: Number(c.duration ?? 0),
    volume: Number(c.volume ?? 1),
    pan: Number(c.pan ?? 0),
    fade_in_ms: Number(c.fade_in_ms ?? 0),
    fade_out_ms: Number(c.fade_out_ms ?? 0),
    eq_low: Number(c.eq_low ?? 0),
    eq_mid: Number(c.eq_mid ?? 0),
    eq_high: Number(c.eq_high ?? 0),
    line_id: (c.line_id as string | null) ?? null,
    audio_path: (c.audio_path as string | null) ?? null,
    color: String(c.color ?? '#a78bfa'),
    muted: Boolean(c.muted),
    meta: c.meta && typeof c.meta === 'object' ? (c.meta as TrackClip['meta']) : {},
  };
}

function normTrack(t: Record<string, unknown>): Track {
  return {
    id: String(t.id),
    project_id: String(t.project_id ?? ''),
    type: (t.type as Track['type']) ?? 'voice',
    audio_path: (t.audio_path as string | null) ?? null,
    volume: Number(t.volume ?? 1),
    pan: Number(t.pan ?? 0),
    start_time: Number(t.start_time ?? 0),
    name: String(t.name ?? t.type ?? tu('s.59fc0d5ee4')),
    character_id: (t.character_id as string | null) ?? null,
    color: String(t.color ?? '#a78bfa'),
    muted: Boolean(t.muted),
    solo: Boolean(t.solo),
    clips: Array.isArray(t.clips) ? (t.clips as Record<string, unknown>[]).map((c) => normClip(c, String(t.id))) : [],
  };
}

function mapSettings(raw: Record<string, unknown>, keyConfigured: boolean): XaiSettings {
  return {
    key_configured: keyConfigured,
    key_preview: keyConfigured ? '••••••••' : '',
    module_enabled: Boolean(raw.xai_enabled),
    daily_budget_usd: Number(raw.xai_daily_limit_usd ?? 0),
    project_budget_usd: Number(raw.xai_project_limit_usd ?? 0),
    confirm_threshold_tokens: Number(raw.xai_confirm_threshold_tokens ?? 8000),
    confirm_threshold_usd: Number(raw.xai_confirm_threshold_usd ?? 0.05),
    system_prompt_style: String(raw.xai_system_prompt_style ?? ''),
    skip_confirm_below_tokens: Number(raw.xai_skip_confirm_below_tokens ?? 0),
    xai_model: String(raw.xai_model ?? 'grok-4.3-latest'),
    xai_reasoning_effort: (raw.xai_reasoning_effort as XaiSettings['xai_reasoning_effort']) || 'low',
    qwen_model_size: String(raw.qwen_model_size ?? '1.7B'),
    qwen_customvoice_path: String(raw.qwen_customvoice_path ?? ''),
    qwen_base_path: String(raw.qwen_base_path ?? ''),
    qwen_voicedesign_path: String(raw.qwen_voicedesign_path ?? ''),
    qwen_stress_lora_path: String(raw.qwen_stress_lora_path ?? ''),
    qwen_stress_lora_enabled: raw.qwen_stress_lora_enabled == null ? true : Boolean(raw.qwen_stress_lora_enabled),
    qwen_fast_code_predictor: Boolean(raw.qwen_fast_code_predictor),
    qwen_talker_graph: Boolean(raw.qwen_talker_graph),
    qwen_deterministic: Boolean(raw.qwen_deterministic),
    tts_validate_enabled: raw.tts_validate_enabled == null ? true : Boolean(raw.tts_validate_enabled),
    tts_retry_attempts: Number(raw.tts_retry_attempts ?? 2),
    tts_short_line_check: raw.tts_short_line_check == null ? true : Boolean(raw.tts_short_line_check),
    tts_short_line_context: Boolean(raw.tts_short_line_context),
    qwen_warmup_on_start: Boolean(raw.qwen_warmup_on_start),
    tts_garble_check_enabled: Boolean(raw.tts_garble_check_enabled),
    tts_garble_asr_model: String(raw.tts_garble_asr_model ?? ''),
    tts_garble_asr_python: String(raw.tts_garble_asr_python ?? ''),
    tts_garble_asr_device: String(raw.tts_garble_asr_device ?? 'cpu'),
    tts_backend: String(raw.tts_backend ?? 'mock'),
    tts_backend_source: String(raw.tts_backend_source ?? 'default'),
    tts_backend_saved: String(raw.tts_backend_saved ?? ''),
    tts_backend_restart_required: Boolean(raw.tts_backend_restart_required),
    runpod_fish_endpoint_id: String(raw.runpod_fish_endpoint_id ?? ''),
    runpod_fish_gpu_price_usd_per_s: raw.runpod_fish_gpu_price_usd_per_s == null ? undefined : Number(raw.runpod_fish_gpu_price_usd_per_s),
    runpod_fish_job_limit_usd: raw.runpod_fish_job_limit_usd == null ? undefined : Number(raw.runpod_fish_job_limit_usd),
    runpod_fish_prefetch: raw.runpod_fish_prefetch == null ? undefined : Number(raw.runpod_fish_prefetch),
    runpod_fish_break_mode: raw.runpod_fish_break_mode === 'split' ? 'split' : 'tag',
    runpod_fish_stress_mode: raw.runpod_fish_stress_mode === 'keep' ? 'keep' : 'strip',
    ruaccent_workdir: String(raw.ruaccent_workdir ?? ''),
    ruaccent_enabled: Boolean(raw.ruaccent_enabled),
  };
}

/**
 * Live HTTP client against /api/v1/. Types in src/types/api.generated.ts
 * are refreshed by `npm run gen:api` from docs/openapi.json.
 */
export class HttpApi implements DramaApi {
  constructor(private readonly base: string) {}

  private url(path: string): string {
    return `${this.base.replace(/\/$/, '')}${path}`;
  }

  private localeHeaders(init?: RequestInit): Record<string, string> {
    const extra: Record<string, string> = { [LOCALE_HEADER]: getLocale() };
    const src = init?.headers;
    if (src && typeof src === 'object' && !Array.isArray(src) && !(src instanceof Headers)) {
      return { ...extra, ...(src as Record<string, string>) };
    }
    return extra;
  }

  private async req<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await fetch(this.url(path), {
      ...init,
      headers: { ...(init?.body ? { 'Content-Type': 'application/json' } : {}), ...this.localeHeaders(init) },
    });
    if (!res.ok) {
      const body = await res.text();
      throw new Error(`${res.status} ${res.statusText}: ${body}`);
    }
    if (res.status === 204) return undefined as T;
    const ct = res.headers.get('content-type') || '';
    if (ct.includes('application/json')) return (await res.json()) as T;
    // Some endpoints may still be JSON without a header.
    const text = await res.text();
    try {
      return JSON.parse(text) as T;
    } catch {
      return text as T;
    }
  }

  private async blob(path: string, init?: RequestInit): Promise<Blob> {
    const res = await fetch(this.url(path), { ...init, headers: this.localeHeaders(init) });
    if (!res.ok) {
      const body = await res.text();
      throw new Error(`${res.status} ${res.statusText}: ${body}`);
    }
    return res.blob();
  }

  listProjects() {
    return this.req<Record<string, unknown>[]>('/api/v1/projects').then((rows) => rows.map(normProject));
  }

  async getProject(id: string): Promise<ProjectDetail> {
    const project = normProject(await this.req<Record<string, unknown>>(`/api/v1/projects/${id}`));
    const [acts, scenes, characters, lines, tracks, mixes] = await Promise.all([
      this.req<Record<string, unknown>[]>(`/api/v1/projects/${id}/acts`).catch(() => []),
      this.req<Record<string, unknown>[]>(`/api/v1/projects/${id}/scenes`).catch(() => []),
      this.req<Record<string, unknown>[]>(`/api/v1/projects/${id}/characters`).catch(() => []),
      this.req<Record<string, unknown>[]>(`/api/v1/projects/${id}/lines`).catch(() => []),
      this.req<Record<string, unknown>[]>(`/api/v1/projects/${id}/tracks`).catch(() => []),
      this.req<Record<string, unknown>[]>(`/api/v1/projects/${id}/mixes`).catch(() => []),
    ]);
    return {
      project,
      acts: acts as ProjectDetail['acts'],
      scenes: scenes.map((s) => ({
        id: String(s.id),
        project_id: String(s.project_id ?? id),
        title: String(s.title ?? ''),
        order: Number(s.order ?? 0),
        act_id: String(s.act_id ?? ''),
      })),
      characters: characters.map((c) => normCharacter(c, id)),
      lines: lines.map(normLine),
      tracks: tracks.map(normTrack),
      mix: normMix(mixes[0], id),
    };
  }

  createProject(input: CreateProjectInput) {
    return this.req<Record<string, unknown>>('/api/v1/projects', {
      method: 'POST',
      body: JSON.stringify({ name: input.name, settings: {} }),
    }).then(normProject);
  }

  async listVoices(): Promise<Voice[]> {
    try {
      const body = await this.req<{
        presets?: Array<Record<string, unknown>>;
        cloned?: Array<Record<string, unknown>>;
        modes?: Array<{ id: string; label: string }>;
      }>('/api/v1/tts/voices');
      const presets = (body.presets ?? []).map((v, i) => ({
        id: String(v.id),
        name: String(v.name ?? v.id),
        kind: 'preset' as const,
        gender: (v.gender as Voice['gender']) || 'other',
        style_tags: (v.style_tags as string[]) || [],
        wave_seed: i + 1,
      }));
      const cloned = (body.cloned ?? []).map((v, i) => ({
        id: String(v.id),
        name: String(v.name ?? tu('s.94ac62d60a')),
        kind: 'cloned' as const,
        gender: (v.gender as Voice['gender']) || 'other',
        style_tags: (v.style_tags as string[]) || [tu('s.dabb6636fb')],
        wave_seed: 100 + i,
      }));
      if (presets.length || cloned.length) return [...presets, ...cloned];
      return (body.modes ?? []).map((m, i) => ({
        id: m.id,
        name: m.label,
        kind: m.id === 'clone' ? 'cloned' as const : 'preset' as const,
        gender: 'other' as const,
        style_tags: [m.id as VoiceMode],
        wave_seed: i + 1,
      }));
    } catch {
      return [];
    }
  }

  async listJobs() {
    const status = await this.getSystemStatus();
    const projects = await this.listProjects().catch(() => []);
    const jobs: GenerationJob[] = [];
    for (const p of projects) {
      const rows = await this.req<Record<string, unknown>[]>(`/api/v1/projects/${p.id}/jobs`).catch(() => []);
      for (const j of rows) {
        jobs.push({
          id: String(j.id),
          project_id: p.id,
          project_name: p.name,
          scope: (j.scope as GenerationJob['scope']) ?? 'project',
          scope_label: String(j.scope ?? 'project'),
          character_id: (j.character_id as string | null) ?? null,
          character_name: null,
          progress: Number(j.progress ?? 0) <= 1 ? Math.round(Number(j.progress ?? 0) * 100) : Number(j.progress ?? 0),
          status: (j.status as GenerationJob['status']) ?? 'queued',
          eta: null,
          took: null,
          error: (j.error as string | null) ?? null,
        });
      }
    }
    return {
      jobs,
      logs: [],
      vram_used_gb: status.vram_used_gb,
      vram_total_gb: status.vram_total_gb,
      gpu_name: status.gpu_name,
    };
  }

  cancelJob(id: string) {
    return this.req<void>(`/api/v1/jobs/${id}/cancel`, { method: 'POST' });
  }

  async retryJob(id: string) {
    await this.req(`/api/v1/jobs/${id}/retry`, { method: 'POST' });
  }

  async getXaiSettings(): Promise<XaiSettings> {
    const [raw, key] = await Promise.all([
      this.req<Record<string, unknown>>('/api/v1/settings'),
      this.req<{ has_key?: boolean; configured?: boolean }>('/api/v1/settings/xai-key/status').catch(() => ({ has_key: false, configured: false })),
    ]);
    return mapSettings(raw, Boolean(key.has_key ?? key.configured));
  }

  async updateXaiSettings(patch: Partial<XaiSettings>): Promise<XaiSettings> {
    const body: Record<string, unknown> = {};
    if (patch.confirm_threshold_tokens != null) body.xai_confirm_threshold_tokens = patch.confirm_threshold_tokens;
    if (patch.confirm_threshold_usd != null) body.xai_confirm_threshold_usd = patch.confirm_threshold_usd;
    if (patch.daily_budget_usd != null) body.xai_daily_limit_usd = patch.daily_budget_usd;
    if (patch.project_budget_usd != null) body.xai_project_limit_usd = patch.project_budget_usd;
    if (patch.module_enabled != null) body.xai_enabled = patch.module_enabled;
    if (patch.skip_confirm_below_tokens != null) body.xai_skip_confirm_below_tokens = patch.skip_confirm_below_tokens;
    if (patch.system_prompt_style != null) body.xai_system_prompt_style = patch.system_prompt_style;
    if (patch.xai_model != null) body.xai_model = patch.xai_model;
    if (patch.xai_reasoning_effort != null) body.xai_reasoning_effort = patch.xai_reasoning_effort;
    if (patch.qwen_model_size != null) body.qwen_model_size = patch.qwen_model_size;
    if (patch.qwen_customvoice_path != null) body.qwen_customvoice_path = patch.qwen_customvoice_path;
    if (patch.qwen_base_path != null) body.qwen_base_path = patch.qwen_base_path;
    if (patch.qwen_voicedesign_path != null) body.qwen_voicedesign_path = patch.qwen_voicedesign_path;
    if (patch.qwen_stress_lora_path != null) body.qwen_stress_lora_path = patch.qwen_stress_lora_path;
    for (const k of ['qwen_stress_lora_enabled', 'qwen_fast_code_predictor', 'qwen_talker_graph', 'qwen_deterministic', 'tts_validate_enabled', 'tts_retry_attempts', 'tts_short_line_check', 'tts_short_line_context', 'qwen_warmup_on_start', 'tts_backend', 'tts_garble_check_enabled', 'tts_garble_asr_model', 'tts_garble_asr_python', 'tts_garble_asr_device',
      'runpod_fish_endpoint_id', 'runpod_fish_gpu_price_usd_per_s', 'runpod_fish_job_limit_usd', 'runpod_fish_prefetch', 'runpod_fish_break_mode', 'runpod_fish_stress_mode'] as const) {
      if (patch[k] != null) body[k] = patch[k];
    }
    if (patch.ruaccent_workdir != null) body.ruaccent_workdir = patch.ruaccent_workdir;
    if (patch.ruaccent_enabled != null) body.ruaccent_enabled = patch.ruaccent_enabled;
    const raw = await this.req<Record<string, unknown>>('/api/v1/settings', {
      method: 'PATCH',
      body: JSON.stringify(body),
    });
    const key = await this.req<{ has_key?: boolean; configured?: boolean }>('/api/v1/settings/xai-key/status').catch(() => ({ has_key: false, configured: false }));
    return mapSettings(raw, Boolean(key.has_key ?? key.configured));
  }

  async saveXaiKey(key: string): Promise<XaiSettings> {
    await this.req('/api/v1/settings/xai-key', { method: 'PUT', body: JSON.stringify({ key }) });
    return this.getXaiSettings();
  }

  async getXaiKeyStatus(): Promise<XaiKeyStatus> {
    const st = await this.req<{
      has_key?: boolean;
      configured?: boolean;
      format_ok?: boolean | null;
      verified?: boolean;
      label?: string;
    }>('/api/v1/settings/xai-key/status');
    const has = Boolean(st.has_key ?? st.configured);
    return {
      has_key: has,
      configured: has,
      format_ok: st.format_ok == null ? null : Boolean(st.format_ok),
      verified: Boolean(st.verified),
      label: String(st.label || (has ? tu('s.b3757d025e') : tu('s.36d4843f55'))),
    };
  }

  async getXaiSession(projectId?: string): Promise<XaiSessionSpend> {
    const q = projectId ? `?project_id=${encodeURIComponent(projectId)}` : '';
    const raw = await this.req<Record<string, unknown>>(`/api/v1/xai/session${q}`).catch(() => ({}) as Record<string, unknown>);
    return {
      session_spent_usd: Number(raw.session_spent_usd ?? 0),
      period: String(raw.period ?? 'day'),
      since: String(raw.since ?? ''),
      count: Number(raw.count ?? 0),
      project_id: raw.project_id != null ? String(raw.project_id) : null,
    };
  }

  async verifyXaiKey() {
    const st = await this.getXaiKeyStatus();
    return { ok: st.has_key, label: st.label };
  }

  async listXaiLogs(projectId?: string): Promise<XAIRequestLog[]> {
    const ids = projectId
      ? [projectId]
      : (await this.listProjects().catch(() => [])).map((p) => p.id);
    const out: XAIRequestLog[] = [];
    for (const id of ids) {
      const rows = await this.req<Record<string, unknown>[]>(`/api/v1/projects/${id}/xai/logs`).catch(() => []);
      for (const r of rows) {
        out.push({
          id: String(r.id),
          project_id: String(r.project_id ?? id),
          timestamp: String(r.timestamp ?? ''),
          mode: (r.mode as XaiMode) ?? 'full',
          prompt_tokens: Number(r.prompt_tokens ?? 0),
          completion_tokens: Number(r.completion_tokens ?? 0),
          total_tokens: r.total_tokens == null ? null : Number(r.total_tokens),
          estimated_cost: r.estimated_cost == null ? null : Number(r.estimated_cost),
          actual_cost: r.actual_cost == null ? null : Number(r.actual_cost),
          status: (r.status as XAIRequestLog['status']) ?? 'pending',
        });
      }
    }
    return out;
  }

  async exportXaiLogsCsv() {
    const projects = await this.listProjects().catch(() => []);
    const id = projects[0]?.id;
    if (!id) return '';
    const res = await fetch(this.url(`/api/v1/projects/${id}/xai/logs.csv`), { headers: this.localeHeaders() });
    if (!res.ok) throw new Error(`CSV export failed: ${res.status}`);
    return res.text();
  }

  async getSystemStatus(): Promise<SystemStatus> {
    try {
      const raw = await this.req<Record<string, unknown>>('/api/v1/system/status').catch(
        () => this.req<Record<string, unknown>>('/api/v1/system/gpu'),
      );
      const vram = (raw.vram as Record<string, unknown>) || {};
      const available = Boolean(raw.gpu_available ?? raw.available ?? vram.available);
      const label = String(raw.gpu_label || raw.label || vram.label || (available ? raw.gpu_name : noData()) || noData());
      const used = raw.vram_used_gb != null ? Number(raw.vram_used_gb) : vram.used_gb != null ? Number(vram.used_gb) : 0;
      const total = raw.vram_total_gb != null ? Number(raw.vram_total_gb) : vram.total_gb != null ? Number(vram.total_gb) : 0;
      const free = vram.free_gb != null ? Number(vram.free_gb) : raw.vram_free_gb != null ? Number(raw.vram_free_gb) : null;
      const backend = raw.backend != null ? String(raw.backend) : null;
      const version = raw.version != null ? String(raw.version) : '';
      return {
        offline: false,
        available,
        label,
        gpu_name: available ? String(raw.gpu_name || label) : noData(),
        gpu_label: available ? String(raw.gpu_label || raw.gpu_name || label) : noData(),
        gpu_available: available,
        backend,
        qwen_model_size: raw.qwen_model_size != null ? String(raw.qwen_model_size) : null,
        voice_mode: raw.voice_mode != null ? String(raw.voice_mode) : null,
        garble_warning: (raw.garble_asr as { warning?: string | null } | undefined)?.warning ?? null,
        device: raw.device != null ? String(raw.device) : null,
        version,
        vram_used_gb: available ? used : 0,
        vram_total_gb: available ? total : 0,
        vram_free_gb: available ? free : null,
        temperature_c: available && raw.temperature_c != null ? Number(raw.temperature_c) : null,
        engine_version: version,
        engine_status: backend || '',
        workers_active: 0,
        disk_free_gb: 0,
        disk_total_gb: 0,
      };
    } catch {
      return {
        offline: true,
        available: false,
        label: noData(),
        gpu_name: noData(),
        vram_used_gb: 0,
        vram_total_gb: 0,
        vram_free_gb: null,
        temperature_c: null,
        engine_version: '',
        engine_status: noData(),
        workers_active: 0,
        disk_free_gb: 0,
        disk_total_gb: 0,
      };
    }
  }

  async getDiff(projectId: string): Promise<DiffChange[]> {
    const { listLogs } = await import('./xai-flow');
    const logs = await listLogs(projectId).catch(() => []);
    const ready = [...logs].reverse().find((l) => l.result?.diff && ['sent', 'cached', 'accepted', 'partial'].includes(l.status));
    const diff = ready?.result?.diff || [];
    return diff.map((item, i) => ({
      line_no: i + 1,
      line_id: item.line_id,
      original: item.original ?? '',
      marked: item.proposed ?? '',
      accepted: null,
      summary: item.character_changed ? tu('s.99fd92da39') : summarize(item.original ?? '', item.proposed ?? ''),
      summary_kind: 'replace' as const,
      character_changed: item.character_changed,
      character_id: item.character_id,
      original_character_id: item.original_character_id,
    }));
  }

  async estimateXai(projectId: string, mode: XaiMode, chars: number): Promise<CostEstimate> {
    const body = await this.req<Record<string, unknown>>(`/api/v1/projects/${projectId}/xai/estimate`, {
      method: 'POST',
      body: JSON.stringify({ mode, text: ' '.repeat(Math.max(0, chars)) }),
    });
    return body as unknown as CostEstimate;
  }

  async confirmXai(projectId: string, mode: XaiMode, _estimate: CostEstimate) {
    const { runConfirmedRequest } = await import('./xai-flow');
    await runConfirmedRequest(projectId, { mode, confirm: true });
    return { ok: true as const };
  }

  updateLine(projectId: string, line: Partial<Line> & { id: string }) {
    return this.req<Record<string, unknown>>(`/api/v1/projects/${projectId}/lines/${line.id}`, {
      method: 'PATCH',
      body: JSON.stringify(line),
    }).then(normLine);
  }

  updateClip(projectId: string, clip: Partial<TrackClip> & { id: string; track_id: string }) {
    return this.req<TrackClip>(`/api/v1/projects/${projectId}/clips/${clip.id}`, {
      method: 'PATCH',
      body: JSON.stringify(clip),
    });
  }

  enqueueGeneration(projectId: string, scope: 'line' | 'scene' | 'character' | 'play' | 'project', targetId?: string) {
    const apiScope = scope === 'play' ? 'project' : scope;
    return this.req<GenerationJob>(`/api/v1/projects/${projectId}/generate`, {
      method: 'POST',
      body: JSON.stringify({ scope: apiScope, target_ids: targetId ? [targetId] : [], force: false }),
    });
  }

  unloadGpu() {
    return this.req<GpuUnloadResult>('/api/v1/system/gpu/unload', { method: 'POST' });
  }

  updateTrack(projectId: string, track: Partial<Track> & { id: string }) {
    return this.req<Record<string, unknown>>(`/api/v1/projects/${projectId}/tracks/${track.id}`, {
      method: 'PATCH',
      body: JSON.stringify(track),
    }).then(normTrack);
  }

  updateMix(projectId: string, patch: Partial<Mix>) {
    return this.req<Record<string, unknown>>(`/api/v1/projects/${projectId}/mixes`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    }).then((m) => normMix(m, projectId));
  }

  updateCharacter(projectId: string, character: Partial<Character> & { id: string }) {
    return this.req<Record<string, unknown>>(`/api/v1/projects/${projectId}/characters/${character.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ voice_profile: character.voice_profile, name: character.name }),
    }).then((c) => normCharacter(c, projectId));
  }

  renderMix(projectId: string) {
    return this.blob(`/api/v1/projects/${projectId}/mixes/render`, { method: 'POST' });
  }

  exportZip(projectId: string, opts?: { include_audio?: boolean; include_xai_log?: boolean }) {
    const q = new URLSearchParams();
    q.set('include_audio', String(opts?.include_audio ?? true));
    q.set('include_xai_log', String(opts?.include_xai_log ?? true));
    return this.blob(`/api/v1/projects/${projectId}/export?${q.toString()}`);
  }

  async exportMarkedText(projectId: string) {
    const res = await fetch(this.url(`/api/v1/projects/${projectId}/export/marked-text`), { headers: this.localeHeaders() });
    if (!res.ok) throw new Error(`export failed: ${res.status}`);
    return res.text();
  }

  async exportTimecodes(projectId: string, format: 'csv' | 'json' | 'srt') {
    const res = await fetch(this.url(`/api/v1/projects/${projectId}/export/timecodes?format=${format}`), { headers: this.localeHeaders() });
    if (!res.ok) throw new Error(`export failed: ${res.status}`);
    return res.text();
  }

  async exportAudio(projectId: string, mode: 'mix' | 'per-line') {
    if (mode === 'per-line') {
      return this.req<{ files: string[] }>(`/api/v1/projects/${projectId}/export/audio?mode=per-line`, { method: 'POST' });
    }
    return this.blob(`/api/v1/projects/${projectId}/export/audio?mode=mix`, { method: 'POST' });
  }
}
