import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { Line, ProjectDetail } from '@/types/models';

const getProject = vi.fn();

vi.mock('@/api/client', () => ({
  api: {
    getProject: (...a: unknown[]) => getProject(...a),
    getXaiSettings: vi.fn().mockResolvedValue({}),
    getSystemStatus: vi.fn().mockResolvedValue({ backend: 'mock', available: false, label: 'нет данных' }),
    updateXaiSettings: vi.fn(),
    unloadGpu: vi.fn(),
  },
  USING_MOCK: false,
}));

vi.mock('@/api/production', async () => {
  const actual = await vi.importActual<typeof import('@/api/production')>('@/api/production');
  return {
    ...actual,
    enqueueGenerate: vi.fn().mockResolvedValue({ id: 'job-1' }),
    listActiveJobs: vi.fn().mockResolvedValue([]),
    listAllJobs: vi.fn().mockResolvedValue([]),
    getQueueState: vi.fn().mockResolvedValue({ paused: false, active: 0, queued: 0, logs: [] }),
    patchLine: vi.fn().mockImplementation(async (_p: string, id: string, patch: Record<string, unknown>) => ({ id, ...patch })),
    patchCharacter: vi.fn(),
    patchProjectSettings: vi.fn(),
  };
});

vi.mock('@/api/tempo', async () => {
  const actual = await vi.importActual<typeof import('@/api/tempo')>('@/api/tempo');
  return {
    ...actual,
    getTempo: vi.fn().mockResolvedValue({ project: null, scenes: {}, lines: {} }),
    setTempo: vi.fn(),
  };
});

import Editor from './Editor';
import { AppStateProvider } from '@/store/AppState';

function L(id: string, order: number, status: Line['status'] = 'draft'): Line {
  return {
    id, scene_id: 's1', character_id: 'c-r', original_text: `Реплика ${order}`, marked_text: `Реплика ${order}`,
    params: {}, audio_path: status === 'ready' ? `audio/${id}.wav` : null, status, seed: null,
    markup_source: 'manual', line_type: 'speech', order, duration_sec: null, note: '', updated_at: 't1',
  };
}

function detail(statuses: Line['status'][]): ProjectDetail {
  return {
    project: {
      id: 'p1', name: 'Вишнёвый сад', created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z',
      settings: { default_temperature: 0.7, default_top_p: 0.9, default_speed: 1, default_seed: 1 },
      xai_token_usage_total: 0, xai_cost_total: 0, description: '', scene_count: 1, character_count: 1,
      scenes_done: 0, generation_status: 'draft', generation_progress: 0, icon: 'masks', filename: 'play.txt',
    },
    acts: [{ id: 'a1', project_id: 'p1', title: 'Акт 1', order: 0 }],
    scenes: [{ id: 's1', project_id: 'p1', title: 'Сцена 1', order: 0, act_id: 'a1' }],
    characters: [
      { id: 'c-r', project_id: 'p1', name: 'Раневская', voice_profile: {}, default_instruct: '', color: '#c4b5fd', description: '', default_emotion: '', line_count: 0 },
    ],
    lines: statuses.map((st, i) => L(`l${i + 1}`, i, st)),
    tracks: [],
    mix: { id: 'm', project_id: 'p1', master_volume: 1, sample_rate: 24000, crossfade_ms: 40, snap: 'none', zoom: 100 },
  };
}

function renderEditor(entry = '/project/p1?line=l1') {
  return render(
    <AppStateProvider>
      <MemoryRouter initialEntries={[entry]}>
        <Routes>
          <Route path="/project/:id" element={<Editor />} />
        </Routes>
      </MemoryRouter>
    </AppStateProvider>,
  );
}

describe('Editor scroll during voicing', () => {
  let scrollIntoView: ReturnType<typeof vi.fn>;
  const proto = Element.prototype as unknown as { scrollIntoView: typeof scrollIntoView };
  let hadScroll: typeof proto.scrollIntoView;

  beforeEach(() => {
    getProject.mockReset();
    scrollIntoView = vi.fn();
    hadScroll = proto.scrollIntoView;
    proto.scrollIntoView = scrollIntoView;
    vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => undefined);
    vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => undefined);
    vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(() => Promise.resolve());
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    proto.scrollIntoView = hadScroll;
    vi.useRealTimers();
  });

  it('keeps scroll put when line statuses update, and «Показать текущую реплику» scrolls only on click', async () => {
    const queued = (): Line['status'][] => ['generating', ...Array.from({ length: 11 }, () => 'queued' as const)];
    const mid = (): Line['status'][] => [...Array.from({ length: 5 }, () => 'ready' as const), 'generating', ...Array.from({ length: 6 }, () => 'queued' as const)];
    const done = (): Line['status'][] => Array.from({ length: 12 }, () => 'ready' as const);

    getProject.mockResolvedValueOnce(detail(queued()));
    getProject.mockResolvedValueOnce(detail(mid()));
    getProject.mockResolvedValue(detail(done()));

    renderEditor();
    await act(async () => { await vi.runOnlyPendingTimersAsync(); });
    await waitFor(() => expect(screen.getByTestId('editor-line-l1')).toBeInTheDocument());
    // ?line=l1 scrolls once after the list mounts
    expect(scrollIntoView).toHaveBeenCalled();
    const afterSelect = scrollIntoView.mock.calls.length;

    await waitFor(() => expect(screen.getByTestId('show-current-line')).toBeInTheDocument());

    // Queue poll reloads detail (~1.5s): statuses change, scroll must not move.
    await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
    await waitFor(() => expect(getProject.mock.calls.length).toBeGreaterThan(1));
    expect(scrollIntoView.mock.calls.length).toBe(afterSelect);

    await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
    expect(scrollIntoView.mock.calls.length).toBe(afterSelect);
    await waitFor(() => expect(screen.queryByTestId('show-current-line')).not.toBeInTheDocument());
    expect(scrollIntoView.mock.calls.length).toBe(afterSelect);
  });

  it('«Показать текущую реплику» calls scrollIntoView for the generating line', async () => {
    const mid: Line['status'][] = [...Array.from({ length: 5 }, () => 'ready' as const), 'generating', ...Array.from({ length: 6 }, () => 'queued' as const)];
    getProject.mockResolvedValue(detail(mid));
    renderEditor('/project/p1');
    await act(async () => { await vi.runOnlyPendingTimersAsync(); });
    await waitFor(() => expect(screen.getByTestId('show-current-line')).toBeInTheDocument());
    scrollIntoView.mockClear();
    fireEvent.click(screen.getByTestId('show-current-line'));
    expect(scrollIntoView).toHaveBeenCalledTimes(1);
    const el = scrollIntoView.mock.instances[0] as HTMLElement;
    expect(el.getAttribute('data-testid')).toBe('editor-line-l6');
  });
});
