import type { DramaApi } from './client';
import type {
  CreateProjectInput,
  Line,
  Project,
  TrackClip,
  XaiMode,
  XaiSettings,
} from '@/types/models';
import type { CostEstimate } from '@/lib/xai-cost';
import { estimateRequest } from '@/lib/xai-cost';
import {
  CHERRY,
  DIFF_CHANGES,
  JOBS,
  PROJECT_DETAILS,
  PROJECTS,
  QUEUE_LOGS,
  QUEUE_STATUS,
  SESSION_SPENT_USD,
  SYSTEM_STATUS,
  VOICES,
  XAI_LOGS,
  XAI_SETTINGS,
} from './mock-data';
import { t as tu } from '@/i18n';

function clone<T>(v: T): T {
  return structuredClone(v);
}

export class MockApi implements DramaApi {
  private projects = clone(PROJECTS);
  private details = clone(PROJECT_DETAILS);
  private jobs = clone(JOBS);
  private settings = clone(XAI_SETTINGS);
  /** The raw key lives only in this closure, never on settings or in responses. */
  private storedKey: string | null = this.settings.key_configured ? 'xai-mock-key-not-returned' : null;
  private sessionSpent = SESSION_SPENT_USD;

  async listProjects() {
    return clone(this.projects);
  }

  async getProject(id: string) {
    const detail = this.details[id];
    if (!detail) throw new Error(tu('t.d064d54509', { p0: id }));
    return clone(detail);
  }

  async createProject(input: CreateProjectInput) {
    const id = `p-${Date.now()}`;
    const project: Project = {
      id,
      name: input.name,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      settings: CHERRY.project.settings,
      xai_token_usage_total: 0,
      xai_cost_total: 0,
      description: input.description,
      scene_count: 0,
      character_count: 0,
      scenes_done: 0,
      generation_status: 'idle',
      generation_progress: 0,
      icon: 'masks',
      filename: `${input.name}.lptts`,
    };
    this.projects.unshift(project);
    this.details[id] = {
      project,
      acts: [],
      scenes: [],
      characters: [],
      lines: [],
      tracks: [],
      mix: { id: `mix-${id}`, project_id: id, master_volume: 0.7, sample_rate: 24000, crossfade_ms: 40, snap: 'beat', zoom: 100 },
    };
    return clone(project);
  }

  async listVoices() {
    return clone(VOICES);
  }

  async listJobs() {
    return {
      jobs: clone(this.jobs),
      logs: clone(QUEUE_LOGS),
      vram_used_gb: QUEUE_STATUS.vram_used_gb,
      vram_total_gb: QUEUE_STATUS.vram_total_gb,
      gpu_name: QUEUE_STATUS.gpu_name,
    };
  }

  async cancelJob(id: string) {
    const job = this.jobs.find((j) => j.id === id);
    if (job && (job.status === 'queued' || job.status === 'generating')) job.status = 'cancelled';
  }

  async retryJob(id: string) {
    const job = this.jobs.find((j) => j.id === id);
    if (job) {
      job.status = 'queued';
      job.progress = 0;
      job.error = null;
    }
  }

  async getXaiSettings() {
    return clone(this.settings);
  }

  async updateXaiSettings(patch: Partial<XaiSettings>) {
    const { key_preview: _ignored, key_configured: _c, ...rest } = patch;
    void _ignored;
    void _c;
    this.settings = { ...this.settings, ...rest };
    return clone(this.settings);
  }

  async saveXaiKey(key: string) {
    this.storedKey = key.trim() ? key : null;
    this.settings.key_configured = Boolean(this.storedKey);
    this.settings.key_preview = this.storedKey ? '••••••••••••••••' : '';
    return clone(this.settings);
  }

  async getXaiKeyStatus() {
    const has = Boolean(this.storedKey);
    return {
      has_key: has,
      configured: has,
      format_ok: has ? true : null,
      verified: false,
      label: has ? tu('s.b3757d025e') : tu('s.36d4843f55'),
    };
  }

  async getXaiSession(projectId?: string) {
    const logs = await this.listXaiLogs(projectId);
    const session_spent_usd = logs.reduce((s, r) => {
      const cost = r.actual_cost != null ? Number(r.actual_cost) : Number(r.estimated_cost || 0);
      return s + (Number.isNaN(cost) ? 0 : cost);
    }, 0);
    return { session_spent_usd, period: 'day', since: '', count: logs.length, project_id: projectId ?? null };
  }

  async verifyXaiKey() {
    const st = await this.getXaiKeyStatus();
    return { ok: st.has_key, label: st.label };
  }

  async listXaiLogs(projectId?: string) {
    const rows = projectId ? XAI_LOGS.filter((r) => r.project_id === projectId) : XAI_LOGS;
    return clone(rows);
  }

  async exportXaiLogsCsv() {
    const header = 'timestamp,mode,prompt_tokens,completion_tokens,estimated_cost,actual_cost,status,project_id';
    const body = XAI_LOGS.map((r) =>
      [r.timestamp, r.mode, r.prompt_tokens, r.completion_tokens, r.estimated_cost, r.actual_cost, r.status, r.project_id].join(','),
    );
    return [header, ...body].join('\n');
  }

  async getSystemStatus() {
    return clone(SYSTEM_STATUS);
  }

  async getDiff(_projectId: string) {
    void _projectId;
    return clone(DIFF_CHANGES);
  }

  async estimateXai(projectId: string, mode: XaiMode, chars: number): Promise<CostEstimate> {
    const project = this.projects.find((p) => p.id === projectId);
    return estimateRequest({
      chars,
      mode,
      project_spent_usd: project?.xai_cost_total ?? 0.42,
      project_budget_usd: this.settings.project_budget_usd,
      session_spent_usd: this.sessionSpent,
      daily_budget_usd: this.settings.daily_budget_usd,
    });
  }

  async confirmXai(_projectId: string, _mode: XaiMode, _estimate: CostEstimate) {
    void _projectId;
    void _mode;
    void _estimate;
    // Intentionally a no-op network-wise: the mock never calls xAI.
    return { ok: true as const };
  }

  async updateLine(projectId: string, line: Partial<Line> & { id: string }) {
    const detail = this.details[projectId];
    const current = detail?.lines.find((l) => l.id === line.id);
    if (!current) throw new Error(tu('s.1780bde95d'));
    Object.assign(current, line);
    return clone(current);
  }

  async updateClip(projectId: string, clip: Partial<TrackClip> & { id: string; track_id: string }) {
    const detail = this.details[projectId];
    const track = detail?.tracks.find((t) => t.id === clip.track_id);
    const current = track?.clips.find((c) => c.id === clip.id);
    if (!current) throw new Error(tu('s.07fff26445'));
    Object.assign(current, clip);
    return clone(current);
  }

  async enqueueGeneration(projectId: string, scope: 'line' | 'scene' | 'character' | 'play', targetId?: string) {
    const project = this.projects.find((p) => p.id === projectId);
    const job = {
      id: String(7000 + this.jobs.length + 1),
      project_id: projectId,
      project_name: project?.name ?? projectId,
      scope,
      scope_label: scope === 'line' ? tu('s.56715c97d0') : scope === 'scene' ? tu('s.83c09a9be6') : scope === 'character' ? tu('s.0d49f60bf9') : tu('s.8d2bca8390'),
      character_id: scope === 'character' ? targetId ?? null : null,
      character_name: null,
      progress: 0,
      status: 'queued' as const,
      eta: null,
      took: null,
      error: null,
    };
    this.jobs.unshift(job);
    return clone(job);
  }


  async unloadGpu() {
    return {
      available: false,
      label: tu('s.fdc64e6ca7'),
      unloaded: true,
      before: { label: tu('s.fdc64e6ca7'), free_mib: null, free_gb: null, total_mib: null },
      after: { label: tu('s.fdc64e6ca7'), free_mib: null, free_gb: null, total_mib: null },
    };
  }
  async updateTrack(projectId: string, track: Partial<import('@/types/models').Track> & { id: string }) {
    const d = this.details[projectId];
    if (!d) throw new Error('not found');
    const cur = d.tracks.find((x) => x.id === track.id);
    if (!cur) throw new Error('not found');
    Object.assign(cur, track);
    return structuredClone(cur);
  }
  async updateMix(projectId: string, patch: Partial<import('@/types/models').Mix>) {
    const d = this.details[projectId];
    if (!d) throw new Error('not found');
    Object.assign(d.mix, patch);
    return structuredClone(d.mix);
  }
  async updateCharacter(projectId: string, character: Partial<import('@/types/models').Character> & { id: string }) {
    const d = this.details[projectId];
    if (!d) throw new Error('not found');
    const cur = d.characters.find((x) => x.id === character.id);
    if (!cur) throw new Error('not found');
    if (character.voice_profile) cur.voice_profile = { ...cur.voice_profile, ...character.voice_profile };
    Object.assign(cur, { ...character, voice_profile: cur.voice_profile });
    return structuredClone(cur);
  }
  async renderMix(_projectId: string) {
    return new Blob([new Uint8Array([82, 73, 70, 70])], { type: 'audio/wav' });
  }
  async exportZip(_projectId: string, _opts?: { include_audio?: boolean; include_xai_log?: boolean }) {
    return new Blob([new Uint8Array([80, 75, 3, 4])], { type: 'application/zip' });
  }
  async exportMarkedText(projectId: string) {
    const d = this.details[projectId];
    return (d?.lines ?? []).map((l) => l.marked_text).join('\n');
  }
  async exportTimecodes(_projectId: string, format: 'csv' | 'json' | 'srt') {
    if (format === 'json') return '{"cues":[]}';
    if (format === 'srt') return '1\n00:00:00,000 --> 00:00:01,000\n.\n';
    return 'start_ms,text\n';
  }
  async exportAudio(_projectId: string, mode: 'mix' | 'per-line') {
    if (mode === 'per-line') return { files: [] };
    return new Blob([new Uint8Array([82, 73, 70, 70])], { type: 'audio/wav' });
  }
}
