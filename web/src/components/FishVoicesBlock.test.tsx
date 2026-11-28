import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

const assignFishVoice = vi.fn().mockResolvedValue({ id: 'c1', name: 'Фёдор' });
const importFishVoices = vi.fn().mockResolvedValue({ added: [], updated: ['vc-M1'], unchanged: ['vc-F1'], errors: [], total: 2 });
vi.mock('@/api/production', async () => {
  const actual = await vi.importActual<typeof import('@/api/production')>('@/api/production');
  return {
    ...actual,
    listFishVoices: vi.fn().mockResolvedValue({ folder: '/data/voices_fish', folder_exists: true, voices: [
      { id: 'vc-M1', name: 'M1 — баритон', description: 'низкий', voice_tag: 'мужчина, баритон', seed: 8, design_seed: 101, kind: 'anchored', has_sample: true, set: 'voice_candidates', gender: 'male' },
      { id: 'vf-F1', name: 'F1_myagkij_s58', description: 'мягкий', seed: 58, kind: 'design', has_sample: false, set: 'voices_fish', gender: 'female' },
    ] }),
    importFishVoices: (...a: unknown[]) => importFishVoices(...a),
    assignFishVoice: (...a: unknown[]) => assignFishVoice(...a),
  };
});
vi.mock('@/api/client', () => ({ api: { getProject: vi.fn().mockResolvedValue({ characters: [{ id: 'c1', name: 'Фёдор' }] }) } }));

import FishVoicesBlock from './FishVoicesBlock';

describe('pc7 D4: Fish block on «Voices»', () => {
  it('lists the library with the confirmed seed, re-reads folders and assigns to a character', async () => {
    render(<FishVoicesBlock projects={[{ id: 'p1', name: 'До утра' } as never]} />);
    expect(await screen.findByTestId('fish-vc-M1')).toHaveTextContent('with a sample');
    expect(screen.getByTestId('fish-seed-vc-M1')).toHaveTextContent('seed 8 · confirmed with a sample (design 101) · set A');
    expect(screen.getByTestId('fish-play-vf-F1')).toBeDisabled();
    fireEvent.click(screen.getByTestId('voices-fish-import'));
    expect(await screen.findByTestId('voices-fish-msg')).toHaveTextContent(/updated 1|1 updated/);
    fireEvent.click(screen.getByTestId('fish-assign-vc-M1'));
    await screen.findByText('Фёдор');
    fireEvent.change(screen.getByTestId('fish-assign-char'), { target: { value: 'c1' } });
    fireEvent.click(screen.getByTestId('fish-assign-apply'));
    await waitFor(() => expect(assignFishVoice).toHaveBeenCalledWith('p1', 'c1', 'vc-M1'));
    expect(await screen.findByTestId('voices-fish-msg')).toHaveTextContent(/assigned: Фёдор/);
  });
});
