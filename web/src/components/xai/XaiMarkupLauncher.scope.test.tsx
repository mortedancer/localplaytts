/**
 * xai_markup_scope: toolbar/launcher always sends concrete line ids and a scope.
 * Empty lineIds without scope=project must not be posted (the old «the whole project» default).
 */
import { act, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/store/AppState', () => ({
  useAppState: () => ({
    settings: { module_enabled: true, skip_confirm_below_tokens: 0, system_prompt_style: 'balanced' },
    patchSettings: vi.fn(),
  }),
}));

import XaiMarkupLauncher from './XaiMarkupLauncher';

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

const sceneIds = ['l1', 'l2', 'l3'];
const allIds = ['l1', 'l2', 'l3', 'l4', 'l5'];

const estBody = {
  chars: 100,
  est_tokens_in: 40,
  est_tokens_out: 20,
  est_tokens_total: 60,
  est_cost_usd: 0.01,
  mode: 'full',
  model: 'mock',
  chars_per_token: 3,
  price_table_placeholder: true,
  chunks: 1,
  scope: 'scene',
  line_count: 3,
  scene_count: 1,
  scene_titles: ['Scene 1 ПУДРА'],
  spent: { project: { cost: 0 }, session: { cost: 0 } },
};

beforeEach(() => { vi.useFakeTimers({ shouldAdvanceTime: true }); });
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('XaiMarkupLauncher scope', () => {
  it('estimates the current scene ids with scope=scene, never an empty line_ids list', async () => {
    const bodies: unknown[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/xai/tickets')) return json(200, []);
      if (url.includes('/xai/estimate')) {
        bodies.push(JSON.parse(String(init?.body || '{}')));
        return json(200, estBody);
      }
      return json(404, { detail: url });
    }));
    render(
      <MemoryRouter>
        <XaiMarkupLauncher
          projectId="p1"
          lineIds={sceneIds}
          allLineIds={allIds}
          scope="scene"
          allowScopeSelect
          mode="full"
        />
      </MemoryRouter>,
    );
    await act(async () => { fireEvent.click(screen.getByTestId('xai-markup-launch')); });
    expect(bodies).toHaveLength(1);
    const body = bodies[0] as { line_ids: string[]; scope: string };
    expect(body.scope).toBe('scene');
    expect(body.line_ids).toEqual(sceneIds);
    expect(body.line_ids).not.toEqual([]);
    expect(await screen.findByTestId('xai-confirm-scope-text')).toHaveTextContent(/Scene 1|Сцена 1|ПУДРА/);
    expect(screen.getByTestId('xai-confirm-line-count').textContent).toMatch(/3 lines/);
  });

  it('re-estimates with all ids when the user picks «the whole project»', async () => {
    const bodies: Array<{ line_ids?: string[]; scope?: string }> = [];
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/xai/tickets')) return json(200, []);
      if (url.includes('/xai/estimate')) {
        const body = JSON.parse(String(init?.body || '{}'));
        bodies.push(body);
        return json(200, {
          ...estBody,
          scope: body.scope,
          line_count: body.scope === 'project' ? 5 : 3,
          scene_count: body.scope === 'project' ? 2 : 1,
          scene_titles: body.scope === 'project' ? ['До утра'] : ['Scene 1 ПУДРА'],
        });
      }
      return json(404, { detail: url });
    }));
    render(
      <MemoryRouter>
        <XaiMarkupLauncher
          projectId="p1"
          lineIds={sceneIds}
          allLineIds={allIds}
          scope="scene"
          allowScopeSelect
          mode="full"
        />
      </MemoryRouter>,
    );
    await act(async () => { fireEvent.click(screen.getByTestId('xai-markup-launch')); });
    const select = await screen.findByTestId('xai-confirm-scope-select');
    await act(async () => { fireEvent.change(select, { target: { value: 'project' } }); });
    expect(bodies.length).toBeGreaterThanOrEqual(2);
    const last = bodies[bodies.length - 1];
    expect(last.scope).toBe('project');
    expect(last.line_ids).toEqual(allIds);
    expect(await screen.findByTestId('xai-confirm-project-warn')).toHaveTextContent(/5 lines.*2 scenes/);
  });

  it('does not post an estimate when the default scope has no lines', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/xai/tickets')) return json(200, []);
      return json(404, { detail: url });
    });
    vi.stubGlobal('fetch', fetchMock);
    render(
      <MemoryRouter>
        <XaiMarkupLauncher projectId="p1" lineIds={[]} allLineIds={allIds} scope="scene" mode="full" />
      </MemoryRouter>,
    );
    await act(async () => { fireEvent.click(screen.getByTestId('xai-markup-launch')); });
    const estimateCalls = fetchMock.mock.calls.filter((c) => String(c[0]).includes('/xai/estimate'));
    expect(estimateCalls).toHaveLength(0);
    expect(screen.getByText(/nothing to send|nothing to speak/)).toBeInTheDocument();
  });

  it('autoOpen waits until the current scene ids are ready, then estimates that scene', async () => {
    const bodies: unknown[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/xai/tickets')) return json(200, []);
      if (url.includes('/xai/estimate')) {
        bodies.push(JSON.parse(String(init?.body || '{}')));
        return json(200, estBody);
      }
      return json(404, { detail: url });
    }));
    const { rerender } = render(
      <MemoryRouter>
        <XaiMarkupLauncher projectId="p1" lineIds={[]} allLineIds={allIds} scope="scene" mode="full" autoOpen />
      </MemoryRouter>,
    );
    await act(async () => { await vi.advanceTimersByTimeAsync(30); });
    expect(bodies).toHaveLength(0);
    expect(screen.queryByText(/нечего отправлять/)).toBeNull();
    rerender(
      <MemoryRouter>
        <XaiMarkupLauncher projectId="p1" lineIds={sceneIds} allLineIds={allIds} scope="scene" mode="full" autoOpen />
      </MemoryRouter>,
    );
    await act(async () => { await vi.advanceTimersByTimeAsync(30); });
    expect(bodies).toHaveLength(1);
    expect((bodies[0] as { line_ids: string[]; scope: string }).line_ids).toEqual(sceneIds);
    expect((bodies[0] as { scope: string }).scope).toBe('scene');
    expect(await screen.findByTestId('xai-confirm-dialog')).toBeTruthy();
  });
});
