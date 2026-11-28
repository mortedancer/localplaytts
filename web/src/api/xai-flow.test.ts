import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from './base';
import { acceptRequest, createRequest, runConfirmedRequest, waitForResult } from './xai-flow';

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('xai-flow', () => {
  it('createRequest treats 409 as needsConfirm and confirm+poll completes the chain', async () => {
    const pending = { id: 'req-1', status: 'pending_confirm', project_id: 'p1', mode: 'full' };
    const sent = {
      id: 'req-1',
      status: 'sent',
      project_id: 'p1',
      mode: 'full',
      result: { diff: [{ line_id: 'L1', original: 'А', proposed: '[тихо] А', changed: true }] },
    };
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/xai/requests') && init?.method === 'POST') {
        return jsonResponse(409, { detail: 'confirmation required', request: pending });
      }
      if (url.endsWith('/xai/requests/req-1/confirm') && init?.method === 'POST') {
        return jsonResponse(200, { ...sent, status: 'estimated' });
      }
      if (url.endsWith('/xai/requests/req-1') && (!init || init.method === 'GET' || init.method === undefined)) {
        return jsonResponse(200, sent);
      }
      return jsonResponse(404, { detail: url });
    });
    vi.stubGlobal('fetch', fetchMock);

    const created = await createRequest('p1', { mode: 'full', confirm: false });
    expect(created.needsConfirm).toBe(true);
    expect(created.log.id).toBe('req-1');
    expect(created.log.status).toBe('pending_confirm');

    const log = await runConfirmedRequest('p1', { mode: 'full', confirm: true });
    expect(log.status).toBe('sent');
    expect(log.result?.diff?.[0].proposed).toContain('тихо');
    const urls = fetchMock.mock.calls.map((c) => String(c[0]));
    expect(urls.some((u) => u.endsWith('/xai/requests'))).toBe(true);
    expect(urls.some((u) => u.includes('/confirm'))).toBe(true);
    expect(urls.some((u) => u.endsWith('/xai/requests/req-1'))).toBe(true);
  });

  it('waitForResult polls until a terminal status', async () => {
    let n = 0;
    vi.stubGlobal('fetch', vi.fn(async () => {
      n += 1;
      const status = n < 3 ? 'estimated' : 'sent';
      return jsonResponse(200, { id: 'r2', status, mode: 'expand' });
    }));
    const log = await waitForResult('r2', { intervalMs: 5 });
    expect(log.status).toBe('sent');
    expect(n).toBeGreaterThanOrEqual(3);
  });

  it('acceptRequest posts all | partial with line ids', async () => {
    const fetchMock = vi.fn(async (_u: RequestInfo | URL, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body || '{}'));
      return jsonResponse(200, { id: 'r3', status: 'partial', result: { applied_line_ids: body.line_ids } });
    });
    vi.stubGlobal('fetch', fetchMock);
    const log = await acceptRequest('r3', 'partial', ['a', 'b']);
    expect(log.status).toBe('partial');
    expect(log.result?.applied_line_ids).toEqual(['a', 'b']);
  });

  it('raises ApiError on non-409 failures', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(402, { detail: 'limit' })));
    await expect(createRequest('p', { mode: 'full', confirm: true })).rejects.toBeInstanceOf(ApiError);
  });

  it('xai-degen-fix: waitForResult follows the one automatic retry of a failed_parse ticket', async () => {
    const seen: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      seen.push(url);
      if (url.endsWith('/xai/requests/orig')) return jsonResponse(200, { id: 'orig', status: 'failed_parse', mode: 'full', auto_retry_id: 'retry' });
      if (url.endsWith('/xai/requests/retry')) return jsonResponse(200, { id: 'retry', status: 'sent', mode: 'full', result: { diff: [] } });
      return jsonResponse(404, { detail: url });
    });
    vi.stubGlobal('fetch', fetchMock);
    const done = await waitForResult('orig', { intervalMs: 1 });
    expect(done.id).toBe('retry');
    expect(done.status).toBe('sent');
    expect(seen.filter((u) => u.endsWith('/xai/requests/orig'))).toHaveLength(1);
  });

  it('xai-degen-fix: failed_parse without a retry is terminal (no endless polling)', async () => {
    const fetchMock = vi.fn(async () => jsonResponse(200, { id: 'x', status: 'failed_parse', mode: 'full', error_en: 'e' }));
    vi.stubGlobal('fetch', fetchMock);
    const done = await waitForResult('x', { intervalMs: 1 });
    expect(done.status).toBe('failed_parse');
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
