import type {
  CreateProjectInput,
  DiffChange,
  GenerationJob,
  Line,
  Project,
  ProjectDetail,
  QueueLogEntry,
  GpuUnloadResult,
  SystemStatus,
  Track,
  TrackClip,
  Mix,
  Character,
  Voice,
  XAIRequestLog,
  XaiMode,
  XaiSettings,
  XaiKeyStatus,
  XaiSessionSpend,
} from '@/types/models';
import type { CostEstimate } from '@/lib/xai-cost';
import { MockApi } from './mock';
import { HttpApi } from './http';

export interface DramaApi {
  listProjects(): Promise<Project[]>;
  getProject(id: string): Promise<ProjectDetail>;
  createProject(input: CreateProjectInput): Promise<Project>;
  listVoices(): Promise<Voice[]>;
  listJobs(): Promise<{
    jobs: GenerationJob[];
    logs: QueueLogEntry[];
    vram_used_gb: number;
    vram_total_gb: number;
    gpu_name: string;
  }>;
  cancelJob(id: string): Promise<void>;
  retryJob(id: string): Promise<void>;
  getXaiSettings(): Promise<XaiSettings>;
  updateXaiSettings(patch: Partial<XaiSettings>): Promise<XaiSettings>;
  /** Store the key locally via the backend; the full value is never returned. */
  saveXaiKey(key: string): Promise<XaiSettings>;
  verifyXaiKey(): Promise<{ ok: boolean; label: string }>;
  getXaiKeyStatus(): Promise<XaiKeyStatus>;
  getXaiSession(projectId?: string): Promise<XaiSessionSpend>;
  listXaiLogs(projectId?: string): Promise<XAIRequestLog[]>;
  exportXaiLogsCsv(): Promise<string>;
  getSystemStatus(): Promise<SystemStatus>;
  getDiff(projectId: string): Promise<DiffChange[]>;
  estimateXai(projectId: string, mode: XaiMode, chars: number): Promise<CostEstimate>;
  /** Mocked: never performs a real xAI request. */
  confirmXai(projectId: string, mode: XaiMode, estimate: CostEstimate): Promise<{ ok: true }>;
  updateLine(projectId: string, line: Partial<Line> & { id: string }): Promise<Line>;
  updateClip(projectId: string, clip: Partial<TrackClip> & { id: string; track_id: string }): Promise<TrackClip>;
  enqueueGeneration(
    projectId: string,
    scope: 'line' | 'scene' | 'character' | 'play' | 'project',
    targetId?: string,
  ): Promise<GenerationJob>;
  unloadGpu(): Promise<GpuUnloadResult>;
  updateTrack(projectId: string, track: Partial<Track> & { id: string }): Promise<Track>;
  updateMix(projectId: string, patch: Partial<Mix>): Promise<Mix>;
  updateCharacter(projectId: string, character: Partial<Character> & { id: string }): Promise<Character>;
  renderMix(projectId: string): Promise<Blob>;
  exportZip(projectId: string, opts?: { include_audio?: boolean; include_xai_log?: boolean }): Promise<Blob>;
  exportMarkedText(projectId: string): Promise<string>;
  exportTimecodes(projectId: string, format: 'csv' | 'json' | 'srt'): Promise<string>;
  exportAudio(projectId: string, mode: 'mix' | 'per-line'): Promise<Blob | { files: string[] }>;
}

function useMock(): boolean {
  const flag = import.meta.env.VITE_USE_MOCK;
  if (flag === 'true') return true;
  // Default is the live backend at 127.0.0.1:4120. Mock stays behind the flag.
  return false;
}

export const api: DramaApi = useMock()
  ? new MockApi()
  : new HttpApi(import.meta.env.VITE_API_URL || 'http://127.0.0.1:4120');

export const USING_MOCK = useMock();
