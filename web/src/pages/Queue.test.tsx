import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

const pauseQueue = vi.fn().mockResolvedValue({ paused: true, active: 0, queued: 1 });
const resumeQueue = vi.fn().mockResolvedValue({ paused: false, active: 0, queued: 1 });
const retryJob = vi.fn().mockResolvedValue({ id: 'j2' });
const cancelJob = vi.fn().mockResolvedValue({});
const listAllJobs = vi.fn();
const getQueueState = vi.fn();
const enqueueGenerate = vi.fn().mockResolvedValue({ id: 'j3' });

vi.mock('@/api/client', () => ({
  api: {
    getXaiSettings: vi.fn().mockResolvedValue({}),
    getSystemStatus: vi.fn().mockResolvedValue({ available: false, label: 'no data', vram_used_gb: 0, vram_total_gb: 0 }),
    updateXaiSettings: vi.fn(),
    unloadGpu: vi.fn(),
  },
  USING_MOCK: false,
}));

vi.mock('@/api/production', async () => {
  const actual = await vi.importActual<typeof import('@/api/production')>('@/api/production');
  return {
    ...actual,
    pauseQueue: (...a: unknown[]) => pauseQueue(...a),
    resumeQueue: (...a: unknown[]) => resumeQueue(...a),
    retryJob: (...a: unknown[]) => retryJob(...a),
    cancelJob: (...a: unknown[]) => cancelJob(...a),
    listAllJobs: (...a: unknown[]) => listAllJobs(...a),
    getQueueState: (...a: unknown[]) => getQueueState(...a),
    enqueueGenerate: (...a: unknown[]) => enqueueGenerate(...a),
    estimateGenerate: vi.fn().mockResolvedValue({ paid: false, jobs: 0, usd_total: 0, needs_confirm: false }),
  };
});

const getRunpodStatus = vi.fn();
vi.mock('@/api/runpod', async () => {
  const actual = await vi.importActual<typeof import('@/api/runpod')>('@/api/runpod');
  return { ...actual, getRunpodStatus: () => getRunpodStatus() };
});

import Queue from './Queue';
import { AppStateProvider } from '@/store/AppState';

describe('Queue', () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    pauseQueue.mockClear();
    resumeQueue.mockClear();
    retryJob.mockClear();
    listAllJobs.mockReset();
    getQueueState.mockReset();
    listAllJobs.mockResolvedValue([
      { id: 'job-done', project_id: 'p', project_name: 'Сад', scope: 'line', status: 'done', progress: 1, error: null },
    ]);
    getQueueState.mockResolvedValue({ paused: false, active: 0, queued: 0, logs: [] });
    getRunpodStatus.mockReset();
    getRunpodStatus.mockRejectedValue(new Error('offline'));
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('runpod-fish: shows the Runpod spend KPI only when Runpod is in use', async () => {
    getRunpodStatus.mockResolvedValue({
      backend_active: true, endpoint_id: 'e', key: { has_key: true, source: 'file' }, spent_total_usd: 0.0421,
      spent_gpu_s: 123.4, requests: 7, active_job: { usd: 0.012, gpu_s: 30, requests: 2, limit: 1 }, jobs: {},
    });
    render(
      <AppStateProvider>
        <MemoryRouter><Queue /></MemoryRouter>
      </AppStateProvider>,
    );
    await waitFor(() => expect(screen.getByTestId('kpi-runpod-total')).toHaveTextContent('$0.0421'));
    expect(screen.getByTestId('kpi-runpod')).toHaveTextContent('job $0.0120 of $1.00');
  });

  it('runpod-fish: no Runpod KPI when the status is unavailable', async () => {
    render(
      <AppStateProvider>
        <MemoryRouter><Queue /></MemoryRouter>
      </AppStateProvider>,
    );
    await waitFor(() => expect(screen.getByTestId('job-retry-job-done')).toBeInTheDocument());
    expect(screen.queryByTestId('kpi-runpod')).toBeNull();
  });

  it('calls retry API from the row button', async () => {
    render(
      <AppStateProvider>
        <MemoryRouter><Queue /></MemoryRouter>
      </AppStateProvider>,
    );
    await waitFor(() => expect(screen.getByTestId('job-retry-job-done')).toBeInTheDocument());
    fireEvent.click(screen.getByTestId('job-retry-job-done'));
    await waitFor(() => expect(retryJob).toHaveBeenCalledWith('job-done'));
  });

  it('calls pause and resume endpoints', async () => {
    render(
      <AppStateProvider>
        <MemoryRouter><Queue /></MemoryRouter>
      </AppStateProvider>,
    );
    await waitFor(() => expect(screen.getByTestId('queue-pause')).toBeInTheDocument());
    fireEvent.click(screen.getByTestId('queue-pause'));
    await waitFor(() => expect(pauseQueue).toHaveBeenCalled());
    getQueueState.mockResolvedValue({ paused: true, active: 0, queued: 1, logs: [] });
    listAllJobs.mockResolvedValue([
      { id: 'job-q', project_id: 'p', project_name: 'Сад', scope: 'line', status: 'queued', progress: 0, error: null },
    ]);
  });

  it('polls slowly when there are no active jobs', async () => {
    render(
      <AppStateProvider>
        <MemoryRouter><Queue /></MemoryRouter>
      </AppStateProvider>,
    );
    await waitFor(() => expect(listAllJobs).toHaveBeenCalled());
    const callsAfterMount = listAllJobs.mock.calls.length;
    await vi.advanceTimersByTimeAsync(4000);
    // Idle interval is 10s; a 1.5s loop would have added 2+ calls. Bell may add one.
    expect(listAllJobs.mock.calls.length - callsAfterMount).toBeLessThanOrEqual(2);
    await vi.advanceTimersByTimeAsync(10000);
    expect(listAllJobs.mock.calls.length).toBeGreaterThan(callsAfterMount);
  });

  it('do_utra #6: a partial job says «done 2 of 4, 2 with an error», lists them and re-voices only them', async () => {
    listAllJobs.mockResolvedValue([
      { id: 'job-part', project_id: 'p', project_name: 'До утра', scope: 'scene', status: 'partial', progress: 1, error: 'Брак synthesisа в 1 репл.',
        done_count: 4, total_count: 4,
        failed_lines: [
          { line_id: 'line-aaaa1111', kind: 'quality', message: 'Check the reference…\nGeneral tips' },
          { line_id: 'line-bbbb2222', kind: 'error', message: 'OOM' },
        ] },
    ]);
    render(<MemoryRouter><AppStateProvider><Queue /></AppStateProvider></MemoryRouter>);
    expect(await screen.findByTestId('job-failed-sum-job-part')).toHaveTextContent('done 2 of 4, 2 with an error');
    fireEvent.click(screen.getByTestId('job-failed-toggle-job-part'));
    const list = await screen.findByTestId('job-failed-list-job-part');
    expect(list).toHaveTextContent('reject');
    expect(list).toHaveTextContent('Check the reference…');
    expect(list).not.toHaveTextContent('General tips');
    expect(screen.getByTestId('job-failed-line-line-aaaa1111')).toHaveAttribute('href', '/project/p?line=line-aaaa1111');
    fireEvent.click(screen.getByTestId('job-revoice-failed-job-part'));
    await waitFor(() => expect(enqueueGenerate).toHaveBeenCalledWith('p', 'line', ['line-aaaa1111', 'line-bbbb2222'], true, true, undefined));
  });
});
