import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';

const previewVoice = vi.fn();
const assignFishVoice = vi.fn();
const patchCharacter = vi.fn();
const listFishVoices = vi.fn();
const pinTake = vi.fn();
const clearPreviewCache = vi.fn();
const warmupEngine = vi.fn();
vi.mock('@/api/production', async () => {
  const actual = await vi.importActual<typeof import('@/api/production')>('@/api/production');
  return {
    ...actual,
    previewVoice: (...a: unknown[]) => previewVoice(...a),
    assignFishVoice: (...a: unknown[]) => assignFishVoice(...a),
    patchCharacter: (...a: unknown[]) => patchCharacter(...a),
    listFishVoices: (...a: unknown[]) => listFishVoices(...a),
    pinTake: (...a: unknown[]) => pinTake(...a),
    clearPreviewCache: (...a: unknown[]) => clearPreviewCache(...a),
    warmupEngine: (...a: unknown[]) => warmupEngine(...a),
    previewCacheStats: async () => ({ files: 3, bytes: 3 * 1048576, max_bytes: 0, max_files: 0 }),
    getEngineState: async () => ({ state: 'loading', mode: 'custom_voice', elapsed_s: 41 }),
  };
});

import { listenLabel } from '@/lib/useListenStatus';
import VoiceLibrary, { assignedKey, plainText, pushCompare, type CompareItem } from './VoiceLibrary';
import type { Character, Line } from '@/types/models';

const FISH = [
  { id: 'fish-a', name: 'Анна — тёплая', description: 'тёплый низкий', seed: 1 },
  { id: 'fish-b', name: 'Анна — звонкая', description: 'звонкий', seed: 2 },
  { id: 'fish-c', name: 'Анна — усталая', description: 'усталый', seed: 3 },
];
const ch = { id: 'c1', project_id: 'p1', name: 'Анна', voice_profile: { mode: 'custom_voice', qwen_speaker: 'Vivian' }, default_instruct: '', color: '#f00' } as unknown as Character;
const lines = [
  { id: 'l1', character_id: 'c1', marked_text: '[тихо] Доброе утро.', original_text: 'Доброе утро.' },
  { id: 'l2', character_id: 'x', marked_text: 'Чужая реплика', original_text: '' },
] as unknown as Line[];

const item = (k: string): CompareItem => ({ key: k, label: k, kind: 'fish', url: 'u' + k, text: 't' });

describe('voices library helpers', () => {
  it('compare strip keeps the last 4, one per voice', () => {
    let s: CompareItem[] = [];
    for (const k of ['a', 'b', 'c', 'd', 'e']) s = pushCompare(s, item(k));
    expect(s.map((x) => x.key)).toEqual(['b', 'c', 'd', 'e']);
    s = pushCompare(s, item('c'));
    expect(s.map((x) => x.key)).toEqual(['b', 'd', 'e', 'c']);
  });
  it('plain text and assigned key', () => {
    expect(plainText('[тихо] Ну <break:300ms> да.')).toBe('Ну да.');
    expect(assignedKey({ mode: 'fish_design', fish_voice_id: 'fish-a' })).toBe('fish:fish-a');
    expect(assignedKey({ mode: 'custom_voice', qwen_speaker: 'Ryan' })).toBe('qwen:Ryan');
    expect(assignedKey({ mode: 'clone' })).toBeNull();
  });
});

describe('VoiceLibrary', () => {
  beforeEach(() => {
    sessionStorage.clear();
    previewVoice.mockReset();
    assignFishVoice.mockReset();
    patchCharacter.mockReset();
    listFishVoices.mockReset().mockResolvedValue({ voices: FISH, folder: '/d/voices_fish', folder_exists: true });
    previewVoice.mockImplementation(async (b: { fish_voice_id?: string; speaker?: string }) => ({ url: `http://x/${b.fish_voice_id || b.speaker}.wav`, text: 'Доброе утро.', usd: 0.001 }));
    vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(() => Promise.resolve());
  });

  it('listen to 3 Fish variants with the character line, compare, assign in one click', async () => {
    const onAssigned = vi.fn();
    assignFishVoice.mockResolvedValue({ ...ch, voice_profile: { mode: 'fish_design', fish_voice_id: 'fish-b' } });
    render(<VoiceLibrary projectId="p1" character={ch} lines={lines} testPrefix="t" onAssigned={onAssigned} />);
    expect(await screen.findByTestId('t-voice-fish-fish-a')).toBeInTheDocument();
    // the character's own line is the default text; another character's line is not offered
    expect(screen.getByTestId('t-text-source')).toHaveValue('line:l1');
    expect(screen.getByTestId('t-text-source').textContent).not.toContain('Чужая');
    expect(screen.getByTestId('t-current-qwen-Vivian')).toBeInTheDocument();
    for (const id of ['fish-a', 'fish-b', 'fish-c']) {
      fireEvent.click(screen.getByTestId(`t-listen-fish-${id}`));
      await waitFor(() => expect(screen.getByTestId(`t-listen-fish-${id}`)).not.toBeDisabled());
    }
    expect(previewVoice).toHaveBeenCalledWith(expect.objectContaining({ fish_voice_id: 'fish-a', text: '[тихо] Доброе утро.' }));
    expect(screen.getAllByTestId(/^t-compare-audio-/)).toHaveLength(3);
    expect(screen.getByTestId('t-compare-2')).toHaveAttribute('data-key', 'fish:fish-c');
    fireEvent.click(screen.getByTestId('t-compare-assign-1'));
    await waitFor(() => expect(assignFishVoice).toHaveBeenCalledWith('p1', 'c1', 'fish-b'));
    expect(onAssigned).toHaveBeenCalledWith(expect.objectContaining({ id: 'c1' }), 'Анна — звонкая');
  });

  it('a ready Qwen voice: plain text (no tags), custom text, assign via patch', async () => {
    patchCharacter.mockResolvedValue(ch);
    render(<VoiceLibrary projectId="p1" character={ch} lines={lines} testPrefix="t" onAssigned={() => undefined} />);
    fireEvent.click(screen.getByTestId('t-listen-qwen-Ryan'));
    await waitFor(() => expect(previewVoice).toHaveBeenCalledWith(expect.objectContaining({ mode: 'custom_voice', speaker: 'Ryan', text: 'Доброе утро.' })));
    fireEvent.change(screen.getByTestId('t-text-source'), { target: { value: 'custom' } });
    fireEvent.change(screen.getByTestId('t-custom-text'), { target: { value: 'Мой текст' } });
    await waitFor(() => expect(screen.getByTestId('t-listen-qwen-Aiden')).not.toBeDisabled());
    fireEvent.click(screen.getByTestId('t-listen-qwen-Aiden'));
    await waitFor(() => expect(previewVoice).toHaveBeenCalledWith(expect.objectContaining({ speaker: 'Aiden', text: 'Мой текст' })));
    fireEvent.click(screen.getByTestId('t-assign-qwen-Ryan'));
    await waitFor(() => expect(patchCharacter).toHaveBeenCalledWith('p1', 'c1', { voice_profile: expect.objectContaining({ mode: 'custom_voice', qwen_speaker: 'Ryan' }) }));
  });

  it('the compare strip survives a remount (kept for the session)', async () => {
    const { unmount } = render(<VoiceLibrary projectId="p1" character={ch} lines={lines} testPrefix="t" onAssigned={() => undefined} />);
    fireEvent.click(await screen.findByTestId('t-listen-fish-fish-a'));
    await screen.findByTestId('t-compare-audio-0');
    unmount();
    render(<VoiceLibrary projectId="p1" character={ch} lines={lines} testPrefix="t" onAssigned={() => undefined} />);
    expect(await screen.findByTestId('t-compare-audio-0')).toHaveAttribute('src', 'http://x/fish-a.wav');
  });
});

describe('pc6 library: sample, pin take, cache, warm-up', () => {
  beforeEach(() => {
    sessionStorage.clear();
    pinTake.mockReset();
    clearPreviewCache.mockReset().mockResolvedValue({ removed: 3, freed_bytes: 3 * 1048576 });
    warmupEngine.mockReset().mockResolvedValue(undefined);
    listFishVoices.mockReset().mockResolvedValue({
      voices: [
        { id: 'vc-F1', name: 'F1 — тёплая', description: 'тёплая', seed: 7, kind: 'anchored', has_sample: true },
        { id: 'vf-B', name: 'B', description: 'хриплый', seed: 9, kind: 'design', has_sample: false },
      ],
      folder: '/d', folder_exists: true,
    });
    previewVoice.mockReset().mockResolvedValue({ url: 'http://x/p.wav', name: 'fish-abc123', text: 'Доброе утро.' });
    vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(() => Promise.resolve());
  });

  it('engine status label: loading with elapsed, else preparing', () => {
    expect(listenLabel(5, { state: 'loading', mode: 'custom_voice', elapsed_s: 41 })).toContain('Загружаю модель (готовые голоса)… 41 с');
    expect(listenLabel(3, { state: 'ready' })).toBe('Готовлю… 3 с');
    expect(listenLabel(0, null)).toBe('Готовлю…');
  });

  it('warm-up on mount, anchored/design badges, free sample, pin a preview, clear cache', async () => {
    const onAssigned = vi.fn();
    pinTake.mockResolvedValue({ ...ch, voice_profile: { mode: 'clone', backend: 'runpod_fish' } });
    render(<VoiceLibrary projectId="p1" character={ch} lines={lines} testPrefix="t" onAssigned={onAssigned} />);
    expect(await screen.findByTestId('t-voice-fish-vc-F1')).toHaveTextContent('Fish · дубль закреплён');
    expect(screen.getByTestId('t-voice-fish-vf-B')).toHaveTextContent('Fish · по описанию');
    expect(warmupEngine).toHaveBeenCalledWith('custom_voice');
    expect(screen.queryByTestId('t-sample-vf-B')).toBeNull();
    fireEvent.click(screen.getByTestId('t-sample-vc-F1'));
    expect(screen.getByTestId('t-compare-0')).toHaveAttribute('data-key', 'fish:vc-F1');
    expect(screen.queryByTestId('t-compare-pin-0')).toBeNull(); // a shipped sample is not a take of this text
    fireEvent.click(screen.getByTestId('t-listen-fish-vf-B'));
    const pinBtn = await screen.findByTestId('t-compare-pin-1');
    fireEvent.click(pinBtn);
    await waitFor(() => expect(pinTake).toHaveBeenCalledWith('p1', 'c1', { preview: 'fish-abc123' }));
    expect(onAssigned).toHaveBeenCalled();
    await waitFor(() => expect(screen.getByTestId('t-cache')).toHaveTextContent('3 файлов, 3.0 МБ'));
    fireEvent.click(screen.getByTestId('t-cache-clear'));
    await waitFor(() => expect(clearPreviewCache).toHaveBeenCalled());
  });
});
