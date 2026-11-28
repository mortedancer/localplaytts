/**
 * [ui-base contract] Shared base URL for the per-stream API modules
 * (api/audio.ts, api/xai-flow.ts, api/production.ts). Each stream owns its
 * own module so http.ts / client.ts stay untouched and merges do not collide.
 */
import { getLocale, LOCALE_HEADER } from '@/i18n';

export const API_BASE: string = import.meta.env.VITE_API_URL || 'http://127.0.0.1:4120';

export class ApiError extends Error {
  constructor(public status: number, message: string, public body?: unknown) {
    super(message);
  }
}

export function apiErrorMessage(body: unknown, fallback: string): string {
  if (!body || typeof body !== 'object') return fallback;
  const rec = body as Record<string, unknown>;
  const detail = rec.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (detail && typeof detail === 'object') {
    const msg = (detail as Record<string, unknown>).message;
    if (typeof msg === 'string' && msg) return msg;
  }
  if (typeof rec.message === 'string' && rec.message) return rec.message;
  return fallback;
}

export async function apiJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(API_BASE + path, {
    ...init,
    headers: init?.body instanceof FormData
      ? { [LOCALE_HEADER]: getLocale(), ...(init?.headers || {}) }
      : { 'Content-Type': 'application/json', [LOCALE_HEADER]: getLocale(), ...(init?.headers || {}) },
  });
  const text = await res.text();
  const body = text ? JSON.parse(text) : undefined;
  if (!res.ok) throw new ApiError(res.status, apiErrorMessage(body, res.statusText), body);
  return body as T;
}
