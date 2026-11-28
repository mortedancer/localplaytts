import { afterEach, describe, expect, it, vi } from 'vitest';
import { JOB_TERMINAL, LINE_STATE_LABEL, jobIsOver, jobPollDelay, mapJobStatus } from '@/api/production';
import { takeFacts } from '@/lib/take-label';

const getJobMock = vi.fn();
vi.mock('@/api/base', async (orig) => {
  const real = await orig<Record<string, unknown>>();
  return { ...real, apiJson: (url: string) => getJobMock(url) };
});

describe('pc-run-fixes-10 G: paid jobs are followed to the end', () => {
  afterEach(() => { vi.useRealTimers(); getJobMock.mockReset(); });

  it('interrupted is terminal; RunPod no-network state has a readable label', () => {
    expect(JOB_TERMINAL).toContain('interrupted');
    expect(jobIsOver('interrupted')).toBe(true);
    expect(jobIsOver('running')).toBe(false);
    expect(mapJobStatus('interrupted')).toBe('error');
    expect(LINE_STATE_LABEL.runpod_wait_net).toBe('ждём ответ RunPod (нет связи)');
    expect(LINE_STATE_LABEL.bad).toBe('брак — дубль сохранён');
  });

  it('poll slows to 10 s after 30 min instead of giving up', () => {
    expect(jobPollDelay(5_000)).toBe(700);
    expect(jobPollDelay(29 * 60_000)).toBe(700);
    expect(jobPollDelay(31 * 60_000)).toBe(10_000);
  });

  it('waitJob has no 60 s limit: a 90 s RunPod queue still ends with the new take', async () => {
    vi.useFakeTimers();
    const { waitJob } = await import('@/api/timeline');
    let t = 0;
    getJobMock.mockImplementation(async () => ({ id: 'j', status: t >= 90_000 ? 'done' : 'running' }));
    const p = waitJob('j');
    for (let i = 0; i < 200 && t < 95_000; i++) { t += 1000; await vi.advanceTimersByTimeAsync(1000); }
    await expect(p).resolves.toEqual({ id: 'j', status: 'done' });
  });

  it('waitJob survives a network blip', async () => {
    vi.useFakeTimers();
    const { waitJob } = await import('@/api/timeline');
    getJobMock
      .mockResolvedValueOnce({ id: 'j', status: 'running' })
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValue({ id: 'j', status: 'interrupted' });
    const p = waitJob('j');
    await vi.advanceTimersByTimeAsync(2000);
    await expect(p).resolves.toEqual({ id: 'j', status: 'interrupted' });
  });
});

describe('pc-run-fixes-10 B1: rejected paid takes are shown, not hidden', () => {
  it('a rejected take says why and what it cost', () => {
    const f = takeFacts({ audio_path: 'audio/clips/x_rej_1.wav', status: 'rejected', reason: 'ASR не совпал', asr_similarity: 0.42,
      engine: 'runpod_fish', seed: 5, paid: true, usd: 0.0021, piece: '2/3' });
    expect(f).toContain('Fish');
    expect(f.join(' · ')).toContain('брак по проверке: ASR не совпал (ASR 42%)');
    expect(f).toContain('кусок 2/3');
    expect(f).toContain('оплачен $0.0021');
    expect(takeFacts({ audio_path: 'a', source: 'recovered' })).toContain('восстановлен после рестарта');
  });
});
