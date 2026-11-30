import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import RunpodPanel from './RunpodPanel';

const KEY = 'rp_TEST_KEY_never_shown_123';
const patchSettings = vi.fn(async () => undefined);
let settings: Record<string, unknown> = {};
const status = {
  backend_active: true, endpoint_id: 'abc123xyz', price_usd_per_s: 0.00034, job_limit_usd: 1,
  key: { has_key: false, source: null as string | null }, problem: null as string | null, spent_total_usd: 0.0123, spent_gpu_s: 36.2, requests: 4,
  active_job: null, jobs: {},
};
const getRunpodStatus = vi.fn(async () => ({ ...status }));
const saveRunpodKey = vi.fn(async (_k: string) => ({ has_key: true, source: 'file' }));
const deleteRunpodKey = vi.fn(async () => ({ has_key: false, source: null }));

vi.mock('@/store/AppState', () => ({ useAppState: () => ({ settings, patchSettings }) }));
vi.mock('@/api/runpod', async () => {
  const actual = await vi.importActual<typeof import('@/api/runpod')>('@/api/runpod');
  return {
    ...actual,
    getRunpodStatus: () => getRunpodStatus(),
    saveRunpodKey: (k: string) => saveRunpodKey(k),
    deleteRunpodKey: () => deleteRunpodKey(),
  };
});

describe('RunpodPanel (runpod-fish)', () => {
  beforeEach(() => {
    patchSettings.mockClear();
    saveRunpodKey.mockClear();
    settings = { tts_backend: 'runpod_fish', runpod_fish_endpoint_id: 'abc123xyz', runpod_fish_gpu_price_usd_per_s: 0.00034, runpod_fish_job_limit_usd: 1 };
  });

  it('shows the money spent and the limit, patches settings', async () => {
    render(<RunpodPanel />);
    await waitFor(() => expect(screen.getByTestId('runpod-spend-total')).toHaveTextContent('$0.0123'));
    expect(screen.getByTestId('runpod-spend')).toHaveTextContent(/requests 4|4 requests/);
    expect(screen.getByTestId('runpod-job-limit')).toHaveValue(1);
    fireEvent.change(screen.getByTestId('runpod-job-limit'), { target: { value: '2.5' } });
    expect(patchSettings).toHaveBeenCalledWith({ runpod_fish_job_limit_usd: 2.5 });
    expect(screen.getByTestId('runpod-prefetch')).toHaveValue(4);
    fireEvent.change(screen.getByTestId('runpod-prefetch'), { target: { value: '6' } });
    expect(patchSettings).toHaveBeenCalledWith({ runpod_fish_prefetch: 6 });
    fireEvent.change(screen.getByTestId('runpod-break-mode'), { target: { value: 'split' } });
    expect(patchSettings).toHaveBeenCalledWith({ runpod_fish_break_mode: 'split' });
    const ep = screen.getByTestId('runpod-endpoint');
    fireEvent.change(ep, { target: { value: ' newep42 ' } });
    fireEvent.blur(ep);
    expect(patchSettings).toHaveBeenCalledWith({ runpod_fish_endpoint_id: 'newep42' });
  });

  it('saves the key through the key endpoint and never renders it', async () => {
    const { container } = render(<RunpodPanel />);
    await waitFor(() => expect(screen.getByTestId('runpod-key-status')).toHaveTextContent('Key not set'));
    const input = screen.getByTestId('runpod-key-input');
    expect(input).toHaveAttribute('type', 'password');
    fireEvent.change(input, { target: { value: KEY } });
    getRunpodStatus.mockResolvedValueOnce({ ...status, key: { has_key: true, source: 'file' } });
    fireEvent.click(screen.getByTestId('runpod-key-save'));
    await waitFor(() => expect(saveRunpodKey).toHaveBeenCalledWith(KEY));
    await waitFor(() => expect(screen.getByTestId('runpod-key-status')).toHaveTextContent('Key is set (file)'));
    expect(input).toHaveValue('');
    expect(container.innerHTML).not.toContain(KEY);
    expect(patchSettings).not.toHaveBeenCalled();
  });

  it('shows the config problem only when runpod is the backend', async () => {
    getRunpodStatus.mockResolvedValueOnce({ ...status, problem: 'RunPod: no API key' });
    render(<RunpodPanel />);
    await waitFor(() => expect(screen.getByTestId('runpod-problem')).toHaveTextContent(/no key|no API key/));
  });
  it('pc10: estimate vs RunPod billing, warning, possibly spent, idle source', async () => {
    getRunpodStatus.mockResolvedValueOnce({ ...status, app_usd_24h: 0.01, provider_usd_24h: 0.0323, provider_error: null,
      billing_warning: 'оценка приложения $0.0100 и данные RunPod $0.0323 за сутки differ by 69%',
      idle_timeout_s: 60, idle_source: 'runpod', possibly_spent_usd: 0.06,
      tickets_unknown: [{ id: 'abcdef1234', status: 'submit_unknown', est_usd: 0.06 }] } as never);
    render(<RunpodPanel />);
    await waitFor(() => expect(screen.getByTestId('runpod-provider-24h')).toHaveTextContent('$0.0323'));
    expect(screen.getByTestId('runpod-billing-warning')).toHaveTextContent('differ by 69%');
    expect(screen.getByTestId('runpod-idle')).toHaveTextContent('60 s (per RunPod data)');
    expect(screen.getByTestId('runpod-possibly')).toHaveTextContent('$0.06');
    expect(screen.getByTestId('runpod-unknown-abcdef1234')).toBeInTheDocument();
  });
});
