/**
 * [ui-base contract] Shared base URL for the per-stream API modules
 * (api/audio.ts, api/xai-flow.ts, api/production.ts). Each stream owns its
 * own module so http.ts / client.ts stay untouched and merges do not collide.
 */
export const API_BASE: string = import.meta.env.VITE_API_URL || 'http://127.0.0.1:4120';

export class ApiError extends Error {
  constructor(public status: number, message: string, public body?: unknown) {
    super(message);
  }
}

export async function apiJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(API_BASE + path, {
    ...init,
    headers: init?.body instanceof FormData ? init?.headers : { 'Content-Type': 'application/json', ...(init?.headers || {}) },
  });
  const text = await res.text();
  const body = text ? JSON.parse(text) : undefined;
  if (!res.ok) throw new ApiError(res.status, (body && (body.detail as string)) || res.statusText, body);
  return body as T;
}
