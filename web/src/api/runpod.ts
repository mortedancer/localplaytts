/**
 * runpod-fish: Fish Audio Drama 3 on Runpod Serverless — key status (never the key itself)
 * and the local spend ledger. None of these calls reach Runpod: the API answers from disk.
 */
import { apiJson } from './base';

export interface RunpodKeyStatus {
  has_key: boolean;
  source?: string | null; // file | env | null
  configured?: boolean;
}

export interface RunpodJobSpend {
  project_id?: string;
  usd: number;
  gpu_s: number;
  requests: number;
  limit?: number;
  status?: string;
  started_at?: string;
  finished_at?: string;
}

export interface RunpodStatus {
  backend_active: boolean;
  endpoint_id: string;
  price_usd_per_s?: number | null;
  job_limit_usd?: number | null;
  key: RunpodKeyStatus;
  problem?: string | null;
  spent_total_usd: number;
  spent_gpu_s: number;
  requests: number;
  active_job?: RunpodJobSpend | null;
  jobs: Record<string, RunpodJobSpend>;
}

export const getRunpodStatus = (projectId?: string) =>
  apiJson<RunpodStatus>('/api/v1/runpod/status' + (projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''));
export const getRunpodKeyStatus = () => apiJson<RunpodKeyStatus>('/api/v1/settings/runpod-key/status');
export const saveRunpodKey = (key: string) =>
  apiJson<RunpodKeyStatus>('/api/v1/settings/runpod-key', { method: 'PUT', body: JSON.stringify({ key }) });
export const deleteRunpodKey = () => apiJson<RunpodKeyStatus>('/api/v1/settings/runpod-key', { method: 'DELETE' });

/** $0.0123 for small sums, $1.23 from a dollar up. */
export function formatRunpodUsd(v: number | null | undefined): string {
  const n = Number(v || 0);
  return '$' + (n >= 1 ? n.toFixed(2) : n.toFixed(4));
}
