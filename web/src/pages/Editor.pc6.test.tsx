import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { ProjectDetail } from '@/types/models';
import { ApiError } from '@/api/base';

const getProject = vi.fn();
const enqueueGenerate = vi.fn();
const selectTake = vi.fn();
const labelTake = vi.fn().mockResolvedValue({});
const startRecheck = vi.fn();
const getRecheck = vi.fn();
let garbleOn = false;
const getJob = vi.fn();
vi.mock('@/api/timeline', async () => {
  const actual = await vi.importActual<typeof import('@/api/timeline')>('@/api/timeline');
  return { ...actual, getJob: (...a: unknown[]) => getJob(...a) };
});

vi.mock('@/api/client', () => ({
  api: {
    getProject: (...a: unknown[]) => getProject(...a),
    getXaiSettings: vi.fn().mockImplementation(async () => ({ tts_garble_check_enabled: garbleOn, tts_validate_enabled: true })),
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
    enqueueGenerate: (...a: unknown[]) => enqueueGenerate(...a),
    estimateGenerate: vi.fn().mockResolvedValue({ paid: false, jobs: 0, usd_total: 0, needs_confirm: false }),
    selectTake: (...a: unknown[]) => selectTake(...a),
    labelTake: (...a: unknown[]) => labelTake(...a),
    startRecheck: (...a: unknown[]) => startRecheck(...a),
    getRecheck: (...a: unknown[]) => getRecheck(...a),
    patchLine: vi.fn().mockImplementation(async (_p: string, id: string, patch: Record<string, unknown>) => ({ id, ...patch })),
    patchCharacter: vi.fn(),
    patchProjectSettings: vi.fn(),
  };
});

import Editor from './Editor';
import { AppStateProvider } from '@/store/AppState';

const L = (id: string, cid: string, extra: Record<string, unknown> = {}) => ({
  id, scene_id: 's1', character_id: cid, original_text: 'Текст ' + id, marked_text: 'Текст ' + id, params: {}, audio_path: null,
  status: 'draft', seed: null, markup_source: 'manual', line_type: 'speech', order: 0, duration_sec: null, note: '', updated_at: 't1', ...extra,
});

function detail(): ProjectDetail {
  return {
    project: {
      id: 'p1', name: 'Кухня', created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z',
      settings: {}, xai_token_usage_total: 0, xai_cost_total: 0, description: '', scene_count: 1, character_count: 2,
      scenes_done: 0, generation_status: 'draft', generation_progress: 0, icon: 'masks', filename: 'k.txt',
    },
    acts: [],
    scenes: [{ id: 's1', project_id: 'p1', title: 'Кухня', order: 0 }],
    characters: [
      { id: 'c-a', project_id: 'p1', name: 'Анна', voice_profile: { mode: 'custom_voice', qwen_speaker: 'Vivian' }, default_instruct: '', color: '#c4b5fd', description: '', default_emotion: '', line_count: 0 },
      { id: 'c-b', project_id: 'p1', name: 'Борис', voice_profile: { mode: 'clone' }, default_instruct: '', color: '#7dd3fc', description: '', default_emotion: '', line_count: 0 },
    ],
    lines: [
      L('l1', 'c-a', { status: 'ready', audio_path: 'audio/clips/l1_b.wav', params: { takes: [
        { audio_path: 'audio/clips/l1_b.wav', created_at: '2026-11-27T13:10:00Z', duration_sec: 1.2, engine: 'runpod_fish', rate: 1.5, voice_name: 'F2 мягкий', voice_ref: 've-1@v2', source: 'generation', seed: 105 },
        { audio_path: 'audio/clips/l1_a.wav', created_at: '2026-11-27T13:00:00Z', duration_sec: 1.4, mode: 'custom_voice', speaker: 'Vivian', source: 'previous', label: 'спокойнее' },
      ] } }),
      L('l2', 'c-b', { status: 'error', params: { tts_error: 'не распознано: ASR не уложился', tts_check: [{ ok: false }] } }),
      L('l3', 'c-a'),
    ],
    tracks: [],
    mix: { id: 'm', project_id: 'p1', master_volume: 1, sample_rate: 24000, crossfade_ms: 40, snap: 'none', zoom: 100 },
  } as unknown as ProjectDetail;
}

function renderEditor(path = '/project/p1') {
  return render(
    <AppStateProvider>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/project/:id" element={<Editor />} />
          <Route path="/project/:id/character/:charId" element={<div data-testid="profile-route" />} />
        </Routes>
      </MemoryRouter>
    </AppStateProvider>,
  );
}

describe('Editor pc-run-fixes-6', () => {
  beforeEach(() => {
    Element.prototype.scrollIntoView = vi.fn();
    vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => undefined);
    vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => undefined);
    garbleOn = false;
    getProject.mockReset();
    getProject.mockResolvedValue(detail());
    enqueueGenerate.mockReset();
    enqueueGenerate.mockResolvedValue({ id: 'job-1', total_count: 3 });
    selectTake.mockReset();
    selectTake.mockResolvedValue({});
  });

  it('blocker 2: garble badge, filter and the «detector off» notice', async () => {
    renderEditor();
    expect(await screen.findByTestId('line-garble-l2')).toHaveTextContent('брак?');
    expect(await screen.findByTestId('garble-off-notice')).toHaveTextContent('выключен');
    const f = screen.getByTestId('filter-garble');
    expect(f).toHaveTextContent('Подозрение на брак (1)');
    fireEvent.click(f);
    await waitFor(() => expect(screen.queryByTestId('editor-line-l1')).toBeNull());
    expect(screen.getByTestId('editor-line-l2')).toBeInTheDocument();
  });

  it('no notice when the detector is on; ?filter=garble opens the filter', async () => {
    garbleOn = true;
    renderEditor('/project/p1?filter=garble');
    await screen.findByTestId('editor-line-l2');
    expect(screen.queryByTestId('editor-line-l3')).toBeNull();
    await waitFor(() => expect(screen.queryByTestId('garble-off-notice')).toBeNull());
  });

  it('characters: voice shown, missing voice flagged, name opens the profile, filter is separate', async () => {
    renderEditor();
    expect(await screen.findByTestId('char-voice-Анна')).toHaveTextContent('Готовый голос · Vivian');
    expect(screen.getByTestId('char-voice-Борис')).toHaveTextContent('нет образца для клона');
    expect(screen.getByTestId('no-voice-notice')).toHaveTextContent('Борис');
    expect(screen.getByTestId('char-count-Анна')).toHaveTextContent('2 строки');
    expect(screen.getByTestId('char-add')).toHaveTextContent('Добавить персонажа');
    fireEvent.click(screen.getByTestId('char-filter-Анна'));
    expect(await screen.findByTestId('char-filter-banner')).toHaveTextContent('Анна');
    fireEvent.click(screen.getByTestId('char-filter-reset'));
    fireEvent.click(screen.getByTestId('char-open-Борис'));
    expect(await screen.findByTestId('profile-route')).toBeInTheDocument();
  });

  it('one run group (line / character / scene) with require_voice; a 409 lists who has no voice', async () => {
    renderEditor();
    fireEvent.click(await screen.findByTestId('editor-line-l3'));
    const group = screen.getByTestId('gen-group');
    fireEvent.click(within(group).getByTestId('generate-selected'));
    await waitFor(() => expect(enqueueGenerate).toHaveBeenCalledWith('p1', 'line', ['l3'], false, true, undefined));
    fireEvent.click(within(group).getByTestId('gen-character'));
    await waitFor(() => expect(enqueueGenerate).toHaveBeenCalledWith('p1', 'character', ['c-a'], false, true, undefined));
    fireEvent.click(screen.getByTestId('gen-force'));
    enqueueGenerate.mockRejectedValueOnce(new ApiError(409, 'x', { detail: { message: 'm', characters: [{ character_id: 'c-b', name: 'Борис', problem: 'нет образца для клона' }] } }));
    fireEvent.click(within(group).getByTestId('start-build'));
    await waitFor(() => expect(enqueueGenerate).toHaveBeenLastCalledWith('p1', 'scene', ['s1'], true, true, undefined));
    expect(await screen.findByTestId('missing-voice-block')).toHaveTextContent('Борис (нет образца для клона)');
  });

  it('Yuzi #7: the toast follows the job — «Озвучиваю сцену… готово k из n» → «Готово: n из n»', async () => {
    getJob.mockReset();
    getJob
      .mockResolvedValueOnce({ id: 'job-1', status: 'running', progress: 0.34 })
      .mockResolvedValue({ id: 'job-1', status: 'done', progress: 1 });
    renderEditor();
    fireEvent.click(await screen.findByTestId('editor-gen-scene'));
    await waitFor(() => expect(screen.getByTestId('editor-toast')).toHaveTextContent(/Озвучиваю сцену… готово \d из \d/));
    await waitFor(() => expect(screen.getByTestId('editor-toast')).toHaveTextContent(/Готово: (\d) из \1/), { timeout: 3000 });
  });

  it('takes: pick a previous take; dates in Moscow time', async () => {
    renderEditor();
    fireEvent.click(await screen.findByTestId('editor-line-l1'));
    const takes = await screen.findByTestId('line-takes');
    expect(takes).toHaveTextContent('ДУБЛИ (2)');
    expect(within(takes).getByTestId('take-current-0')).toBeInTheDocument();
    expect(takes).toHaveTextContent('27 ноября 2026, 16:00');
    fireEvent.click(within(takes).getByTestId('take-pick-1'));
    await waitFor(() => expect(selectTake).toHaveBeenCalledWith('p1', 'l1', 'audio/clips/l1_a.wav'));
  });

  it('pc7 D6: each take says engine / voice / tempo / source; the label is editable', async () => {
    renderEditor();
    fireEvent.click(await screen.findByTestId('editor-line-l1'));
    const takes = await screen.findByTestId('line-takes');
    expect(within(takes).getByTestId('take-facts-0')).toHaveTextContent('Fish · F2 мягкий v2 · ×1.5 · seed 105');
    expect(within(takes).getByTestId('take-facts-1')).toHaveTextContent('Qwen · Vivian · прежний');
    expect(within(takes).getByTestId('take-label-1')).toHaveTextContent('спокойнее');
    fireEvent.click(within(takes).getByTestId('take-label-0'));
    const input = within(takes).getByTestId('take-label-input-0');
    fireEvent.change(input, { target: { value: 'Fish ×1.5 — лучший' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => expect(labelTake).toHaveBeenCalledWith('p1', 'l1', 'audio/clips/l1_b.wav', 'Fish ×1.5 — лучший'));
  });
  it('Yuzi #2: «Перепроверить сцену» shows progress, marks the found take «брак?» and opens the filter', async () => {
    startRecheck.mockResolvedValue({ state: 'running', total: 2, done: 0, suspects: [], errors: [] });
    getRecheck.mockResolvedValue({ state: 'done', total: 2, done: 2, suspects: [{ line_id: 'l1', reason: 'почти тишина' }], errors: [] });
    renderEditor();
    const btn = await screen.findByTestId('recheck-scene');
    const d = detail();
    d.lines[0] = { ...d.lines[0], params: { ...(d.lines[0].params as object), garble_suspect: { reason: 'почти тишина' } } } as never;
    getProject.mockResolvedValue(d);
    fireEvent.click(btn);
    await waitFor(() => expect(startRecheck).toHaveBeenCalledWith('p1', { scene_id: 's1' }));
    expect(await screen.findByTestId('recheck-result', {}, { timeout: 3000 })).toHaveTextContent('Проверено 2 из 2: подозрений 1');
    expect(await screen.findByTestId('line-garble-l1')).toHaveAttribute('title', 'почти тишина');
    expect(screen.getByTestId('filter-garble')).toHaveClass('active');
  });

  it('pc8: Shift range on the checkboxes; «Озвучить отмеченные (N)» sends the marked lines with force', async () => {
    renderEditor();
    await screen.findByTestId('editor-line-l3');
    fireEvent.click(screen.getByTestId('line-check-l1'));
    fireEvent.click(screen.getByTestId('line-check-l3'), { shiftKey: true });
    for (const id of ['l1', 'l2', 'l3']) expect(screen.getByTestId(`line-check-${id}`)).toBeChecked();
    expect(screen.getByTestId('mass-generate')).toHaveTextContent('Озвучить выбранные (3)');
    // the cursor stays on another line: the main inspector button still takes the marked ones
    fireEvent.click(screen.getByTestId('editor-line-l2'));
    const marked = await screen.findByTestId('generate-marked');
    expect(marked).toHaveTextContent('Озвучить отмеченные (3)');
    expect(screen.getByTestId('generate-selected')).toHaveTextContent('Эту реплику');
    fireEvent.click(marked);
    await waitFor(() => expect(enqueueGenerate).toHaveBeenCalledWith('p1', 'line', ['l1', 'l2', 'l3'], true, true, undefined));
    // Shift-click unchecks a range with the clicked box's new state
    fireEvent.click(screen.getByTestId('line-check-l2'), { shiftKey: true });
    expect(screen.getByTestId('line-check-l3')).not.toBeChecked();
    expect(screen.getByTestId('line-check-l2')).not.toBeChecked();
    expect(screen.getByTestId('line-check-l1')).toBeChecked();
    expect(screen.queryByTestId('generate-marked')).toBeNull();   // < 2 marked: only «Эту реплику»
  });
});
