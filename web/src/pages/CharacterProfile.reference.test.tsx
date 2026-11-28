import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const getReferenceCheck = vi.fn();
const normalizeReference = vi.fn();
const denoiseReference = vi.fn();
const uploadReference = vi.fn();

const detail = {
  project: { id: 'p1', name: 'До утра' },
  scenes: [],
  lines: [],
  characters: [
    { id: 'kira', name: 'КИРА', color: '#c66', default_instruct: '',
      voice_profile: { mode: 'clone', reference_audio_path: 'audio/reference/kira.wav', reference_transcript: 'Привет!' } },
  ],
};

vi.mock('@/api/client', () => ({ api: { getProject: vi.fn(async () => detail) }, USING_MOCK: false }));
vi.mock('@/api/production', async () => {
  const actual = await vi.importActual<typeof import('@/api/production')>('@/api/production');
  return {
    ...actual,
    getReferenceCheck: (...a: unknown[]) => getReferenceCheck(...a),
    normalizeReference: (...a: unknown[]) => normalizeReference(...a),
    denoiseReference: (...a: unknown[]) => denoiseReference(...a),
    uploadReference: (...a: unknown[]) => uploadReference(...a),
  };
});
vi.mock('@/store/AppState', () => ({
  useAppState: () => ({ status: { backend: 'qwen', available: false, label: 'нет данных' }, settings: {}, theme: 'dark', toggleTheme: vi.fn() }),
}));
vi.mock('@/components/Chrome', () => ({
  AppShell: ({ children }: { children: unknown }) => <div>{children as never}</div>,
  DefaultActions: () => null,
  EngineSideFooter: () => null,
  projectNav: () => [],
}));
vi.mock('@/components/LineMiniPlayer', () => ({ default: () => <div data-testid="mini" /> }));

import CharacterProfile from './CharacterProfile';

const KIRA = {
  duration_sec: 13.3, rms_dbfs: -36.5, peak_dbfs: -20, voiced_ratio: 0.8, ok: false, quiet: true,
  warnings: ['референс тихий: RMS -36.5 dBFS (нужно не тише -30 dBFS) — клон на тихом референсе часто выдаёт тишину вместо реплик; нормализуйте громкость или перезапишите'],
};

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/project/p1/character/kira']}>
      <Routes><Route path="/project/:id/character/:charId" element={<CharacterProfile />} /></Routes>
    </MemoryRouter>,
  );
}

describe('CharacterProfile — quiet reference (pc-run-fixes-5 #4)', () => {
  beforeEach(() => {
    const after = { ...KIRA, rms_dbfs: -20, peak_dbfs: -3.5, ok: true, quiet: false, warnings: [] };
    normalizeReference.mockReset().mockResolvedValue({ ...after, normalized: true, gain_db: 16.5, rms_dbfs_before: -36.5 });
    // the server's state: quiet until normalized
    getReferenceCheck.mockReset().mockImplementation(async () => (normalizeReference.mock.calls.length ? after : KIRA));
  });

  it('warns about КИРА-like −36.5 dBFS reference and normalizes on click', async () => {
    renderPage();
    const warn = await screen.findByTestId('char-ref-warning');
    expect(warn).toHaveTextContent('референс тихий');
    expect(screen.getByTestId('char-ref-stats')).toHaveTextContent('RMS -36.5 dBFS');
    fireEvent.click(screen.getByTestId('char-ref-normalize'));
    await waitFor(() => expect(normalizeReference).toHaveBeenCalledWith('p1', 'kira'));
    await waitFor(() => expect(screen.queryByTestId('char-ref-warning')).toBeNull());
    expect(screen.getByTestId('char-msg')).toHaveTextContent('+16.5 дБ');
    expect(screen.getByTestId('char-ref-stats')).toHaveTextContent('RMS -20.0 dBFS');
  });

  it('a normal reference shows stats only', async () => {
    getReferenceCheck.mockResolvedValue({ ...KIRA, rms_dbfs: -19.8, ok: true, quiet: false, warnings: [] });
    renderPage();
    expect(await screen.findByTestId('char-ref-stats')).toHaveTextContent('RMS -19.8 dBFS');
    expect(screen.queryByTestId('char-ref-warning')).toBeNull();
  });

  it('do_utra #2: a noisy reference offers «Очистить от шума»', async () => {
    const noisy = { ...KIRA, rms_dbfs: -22, quiet: false, noisy: true, snr_db: 18, warnings: ['в референсе шумно: …'] };
    getReferenceCheck.mockReset().mockResolvedValue(noisy);
    denoiseReference.mockReset().mockResolvedValue({ ...noisy, noisy: false, snr_db: 31, warnings: [], ok: true, denoised: true });
    renderPage();
    fireEvent.click(await screen.findByTestId('char-ref-denoise'));
    await waitFor(() => expect(denoiseReference).toHaveBeenCalledWith('p1', 'kira'));
    expect(await screen.findByTestId('char-msg')).toHaveTextContent('речь громче шума на 31 дБ');
  });

  it('do_utra #4: a 31 s recording opens the trim picker and uploads the chosen cut', async () => {
    const { ReferenceTooLongError } = await import('@/api/production');
    uploadReference.mockReset()
      .mockRejectedValueOnce(new ReferenceTooLongError({ message: 'длинно', too_long: true, duration_sec: 31.4, suggested: { start: 8, end: 20 }, peaks: [0.1, 0.5, 0.9] }))
      .mockResolvedValueOnce({ ...detail.characters[0], reference_check: { ...KIRA, rms_dbfs: -20, quiet: false, warnings: [] } });
    renderPage();
    const input = await screen.findByTestId('char-ref-file');
    const file = new File([new Uint8Array(10)], 'dasha.mp3', { type: 'audio/mpeg' });
    fireEvent.change(input, { target: { files: [file] } });
    expect(await screen.findByTestId('char-ref-trim')).toHaveTextContent('dasha.mp3');
    fireEvent.click(screen.getByTestId('char-ref-trim-apply'));
    await waitFor(() => expect(uploadReference).toHaveBeenLastCalledWith('p1', 'kira', file, 'Привет!', false, { trim_start: 8, trim_end: 20 }));
    await waitFor(() => expect(screen.queryByTestId('char-ref-trim')).toBeNull());
  });
});
