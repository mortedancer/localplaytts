import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const getReferenceCheck = vi.fn();
const normalizeReference = vi.fn();

const detail = {
  project: { id: 'p1', name: 'Дядя Ваня' },
  scenes: [],
  lines: [],
  characters: [
    { id: 'sonya', name: 'СОНЯ', color: '#c66', default_instruct: '',
      voice_profile: { mode: 'clone', reference_audio_path: 'audio/reference/sonya.wav', reference_transcript: 'Привет!' } },
  ],
};

vi.mock('@/api/client', () => ({ api: { getProject: vi.fn(async () => detail) }, USING_MOCK: false }));
vi.mock('@/api/production', async () => {
  const actual = await vi.importActual<typeof import('@/api/production')>('@/api/production');
  return {
    ...actual,
    getReferenceCheck: (...a: unknown[]) => getReferenceCheck(...a),
    normalizeReference: (...a: unknown[]) => normalizeReference(...a),
  };
});
vi.mock('@/store/AppState', () => ({
  useAppState: () => ({ status: { backend: 'qwen', available: false, label: 'нет данных' }, settings: {}, theme: 'dark', toggleTheme: vi.fn() }),
}));
vi.mock('@/components/Chrome', () => ({
  AppShell: ({ children }: { children: unknown }) => <div>{children as never}</div>,
  DefaultActions: () => null,
  EngineSideFooter: () => null,
}));
vi.mock('@/components/LineMiniPlayer', () => ({ default: () => <div data-testid="mini" /> }));

import CharacterProfile from './CharacterProfile';

const SONYA = {
  duration_sec: 13.3, rms_dbfs: -36.5, peak_dbfs: -20, voiced_ratio: 0.8, ok: false, quiet: true,
  warnings: ['референс тихий: RMS -36.5 dBFS (нужно не тише -30 dBFS) — клон на тихом референсе часто выдаёт тишину вместо реплик; нормализуйте громкость или перезапишите'],
};

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/project/p1/character/sonya']}>
      <Routes><Route path="/project/:id/character/:charId" element={<CharacterProfile />} /></Routes>
    </MemoryRouter>,
  );
}

describe('CharacterProfile — quiet reference (pc-run-fixes-5 #4)', () => {
  beforeEach(() => {
    const after = { ...SONYA, rms_dbfs: -20, peak_dbfs: -3.5, ok: true, quiet: false, warnings: [] };
    normalizeReference.mockReset().mockResolvedValue({ ...after, normalized: true, gain_db: 16.5, rms_dbfs_before: -36.5 });
    // the server's state: quiet until normalized
    getReferenceCheck.mockReset().mockImplementation(async () => (normalizeReference.mock.calls.length ? after : SONYA));
  });

  it('warns about СОНЯ-like −36.5 dBFS reference and normalizes on click', async () => {
    renderPage();
    const warn = await screen.findByTestId('char-ref-warning');
    expect(warn).toHaveTextContent('референс тихий');
    expect(screen.getByTestId('char-ref-stats')).toHaveTextContent('RMS -36.5 dBFS');
    fireEvent.click(screen.getByTestId('char-ref-normalize'));
    await waitFor(() => expect(normalizeReference).toHaveBeenCalledWith('p1', 'sonya'));
    await waitFor(() => expect(screen.queryByTestId('char-ref-warning')).toBeNull());
    expect(screen.getByTestId('char-msg')).toHaveTextContent('+16.5 дБ');
    expect(screen.getByTestId('char-ref-stats')).toHaveTextContent('RMS -20.0 dBFS');
  });

  it('a normal reference shows stats only', async () => {
    getReferenceCheck.mockResolvedValue({ ...SONYA, rms_dbfs: -19.8, ok: true, quiet: false, warnings: [] });
    renderPage();
    expect(await screen.findByTestId('char-ref-stats')).toHaveTextContent('RMS -19.8 dBFS');
    expect(screen.queryByTestId('char-ref-warning')).toBeNull();
  });
});
