import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { ProjectDetail } from '@/types/models';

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
    listAllJobs: vi.fn().mockResolvedValue([]),
    getQueueState: vi.fn().mockResolvedValue({ paused: false, active: 0, queued: 0, logs: [] }),
    patchLine: vi.fn().mockImplementation(async (_p: string, id: string, patch: Record<string, unknown>) => ({ id, ...patch })),
    patchCharacter: vi.fn(),
    patchProjectSettings: vi.fn(),
  };
});

import Editor from './Editor';
import { AppStateProvider } from '@/store/AppState';

function detail(): ProjectDetail {
  return {
    project: {
      id: 'p1', name: 'Вишнёвый сад', created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z',
      settings: { default_temperature: 0.7, default_top_p: 0.9, default_speed: 1, default_seed: 1 },
      xai_token_usage_total: 0, xai_cost_total: 0, description: '', scene_count: 2, character_count: 3,
      scenes_done: 0, generation_status: 'draft', generation_progress: 0, icon: 'masks', filename: 'play.txt',
    },
    acts: [{ id: 'a1', project_id: 'p1', title: 'Акт 1', order: 0 }],
    scenes: [
      { id: 's1', project_id: 'p1', title: 'Сцена 1', order: 0, act_id: 'a1' },
      { id: 's2', project_id: 'p1', title: 'Сцена 2', order: 1, act_id: 'a1' },
    ],
    characters: [
      { id: 'c-r', project_id: 'p1', name: 'Раневская', voice_profile: {}, default_instruct: '', color: '#c4b5fd', description: '', default_emotion: '', line_count: 0 },
      { id: 'c-g', project_id: 'p1', name: 'Гаев', voice_profile: {}, default_instruct: '', color: '#7dd3fc', description: '', default_emotion: '', line_count: 0 },
      { id: 'c-l', project_id: 'p1', name: 'Лопахин', voice_profile: {}, default_instruct: '', color: '#f9a8d4', description: '', default_emotion: '', line_count: 0 },
    ],
    lines: [
      { id: 'l1', scene_id: 's1', character_id: 'c-r', original_text: 'Пришёл...', marked_text: 'Пришёл...', params: {}, audio_path: null, status: 'draft', seed: null, markup_source: 'manual', line_type: 'speech', order: 0, duration_sec: null, note: '', updated_at: 't1' },
      { id: 'l2', scene_id: 's1', character_id: 'c-g', original_text: 'Да, сестра.', marked_text: 'Да, сестра.', params: {}, audio_path: null, status: 'draft', seed: null, markup_source: 'manual', line_type: 'speech', order: 1, duration_sec: null, note: '', updated_at: 't1' },
      { id: 'l3', scene_id: 's1', character_id: 'c-r', original_text: 'Я так устала.', marked_text: 'Я так устала.', params: {}, audio_path: null, status: 'draft', seed: null, markup_source: 'manual', line_type: 'speech', order: 2, duration_sec: null, note: '', updated_at: 't1' },
      { id: 'l4', scene_id: 's2', character_id: 'c-l', original_text: 'Имение продаётся.', marked_text: 'Имение продаётся.', params: {}, audio_path: null, status: 'draft', seed: null, markup_source: 'manual', line_type: 'speech', order: 0, duration_sec: null, note: '', updated_at: 't1' },
    ],
    tracks: [],
    mix: { id: 'm', project_id: 'p1', master_volume: 1, sample_rate: 24000, crossfade_ms: 40, snap: 'none', zoom: 100 },
  };
}

function renderEditor() {
  return render(
    <AppStateProvider>
      <MemoryRouter initialEntries={['/project/p1']}>
        <Routes>
          <Route path="/project/:id" element={<Editor />} />
        </Routes>
      </MemoryRouter>
    </AppStateProvider>,
  );
}

describe('Editor', () => {
  beforeEach(() => {
    getProject.mockReset();
    getProject.mockResolvedValue(detail());
  });

  it('shows real character line counts (Раневская — 2)', async () => {
    renderEditor();
    await waitFor(() => expect(screen.getByTestId('char-count-Раневская')).toHaveTextContent('2 строк'));
    expect(screen.getByTestId('char-count-Гаев')).toHaveTextContent('1 строк');
    expect(screen.getByTestId('char-count-Лопахин')).toHaveTextContent('1 строк');
    expect(screen.queryByText('Прочие')).toBeNull();
  });

  it('filters lines by scene', async () => {
    renderEditor();
    await waitFor(() => expect(screen.getByTestId('line-list')).toBeInTheDocument());
    // default first scene has 3 lines
    expect(screen.getByTestId('line-list').querySelectorAll('.prod-line-row')).toHaveLength(3);
    fireEvent.click(screen.getByTestId('scene-s2'));
    expect(screen.getByTestId('line-list').querySelectorAll('.prod-line-row')).toHaveLength(1);
    expect(screen.getByText('Имение продаётся.')).toBeInTheDocument();
  });

  it('shows character name on a line', async () => {
    renderEditor();
    await waitFor(() => expect(screen.getAllByTestId('editor-line-character')[0]).toHaveTextContent('Раневская'));
  });

  it('row ▶ plays through the right mini-player and its time follows the line (pc-run-fixes #7)', async () => {
    const d = detail();
    d.lines[0] = { ...d.lines[0], audio_path: 'audio/clips/l1_a.wav', status: 'ready', duration_sec: 2 };
    d.lines[1] = { ...d.lines[1], audio_path: 'audio/clips/l2_a.wav', status: 'ready', duration_sec: 1 };
    getProject.mockResolvedValue(d);
    const played: HTMLMediaElement[] = [];
    const paused: HTMLMediaElement[] = [];
    const playSpy = vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(function (this: HTMLMediaElement) {
      played.push(this);
      Object.defineProperty(this, 'paused', { value: false, configurable: true });
      return Promise.resolve();
    });
    const pauseSpy = vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(function (this: HTMLMediaElement) {
      paused.push(this);
      Object.defineProperty(this, 'paused', { value: true, configurable: true });
    });
    const loadSpy = vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => undefined);
    const proto = Element.prototype as unknown as { scrollIntoView?: () => void };
    const hadScroll = proto.scrollIntoView;
    proto.scrollIntoView = () => undefined;
    try {
      renderEditor();
      await waitFor(() => expect(screen.getByTestId('line-play-l1')).not.toBeDisabled());
      fireEvent.click(screen.getByTestId('line-play-l1'));
      await waitFor(() => expect(played).toHaveLength(1));
      const el = played[0];
      expect(el.src).toContain('l1');
      await waitFor(() => expect(screen.getByTestId('line-play-l1')).toHaveAttribute('data-playing', 'true'));
      expect(screen.getByTestId('line-mini-player-play')).toHaveAttribute('title', 'Пауза');
      // The audio advances: the right-hand player shows the playing line's time.
      Object.defineProperty(el, 'duration', { value: 2, configurable: true });
      Object.defineProperty(el, 'currentTime', { value: 1.25, configurable: true, writable: true });
      fireEvent(el, new Event('loadedmetadata'));
      fireEvent(el, new Event('timeupdate'));
      await waitFor(() => expect(screen.getByTestId('line-mini-player-time')).toHaveTextContent('00:01.25 / 00:02.00'));
      // ▶ on the same row again pauses.
      fireEvent.click(screen.getByTestId('line-play-l1'));
      await waitFor(() => expect(screen.getByTestId('line-play-l1')).toHaveAttribute('data-playing', 'false'));
      // ▶ on another row switches the player to that line and plays it.
      fireEvent.click(screen.getByTestId('line-play-l2'));
      await waitFor(() => expect(played).toHaveLength(2));
      expect(played[1].src).toContain('l2');
      await waitFor(() => expect(screen.getByTestId('line-play-l2')).toHaveAttribute('data-playing', 'true'));
      expect(screen.getByTestId('line-play-l1')).toHaveAttribute('data-playing', 'false');
      // pc-run-fixes-3 #4: the hook resets the reused element's clock on a new line; wait for
      // the render instead of asserting synchronously (flaky under load).
      expect(el.currentTime).toBe(0);
      await waitFor(() => expect(screen.getByTestId('line-mini-player-time')).toHaveTextContent('00:00.00 /'));
    } finally {
      playSpy.mockRestore();
      pauseSpy.mockRestore();
      loadSpy.mockRestore();
      proto.scrollIntoView = hadScroll;
    }
  });
});
