/**
 * Functional e2e against the live FastAPI backend with MockTTS.
 * No real xAI calls, no model downloads.
 */
import { test, expect } from '@playwright/test';
import { API, readIds } from './ids';

test.describe('live API with MockTTS', () => {
  test('line audio and ffmpeg mix render return WAV', async ({ request }) => {
    const ids = readIds();
    const audio = await request.get(`${API}/api/v1/projects/${ids.projectId}/lines/${ids.lineId}/audio`);
    expect(audio.ok()).toBeTruthy();
    const wav = await audio.body();
    expect(wav.subarray(0, 4).toString()).toBe('RIFF');

    const mix = await request.post(`${API}/api/v1/projects/${ids.projectId}/mixes/render`);
    expect(mix.ok()).toBeTruthy();
    const mixBody = await mix.body();
    expect(mixBody.subarray(0, 4).toString()).toBe('RIFF');
  });

  test('clip start_time can be moved and is persisted', async ({ request }) => {
    const ids = readIds();
    const tracks = await (await request.get(`${API}/api/v1/projects/${ids.projectId}/tracks`)).json();
    const clip = tracks.flatMap((t: { clips?: Array<{ id: string; start_time: number }> }) => t.clips || [])[0];
    expect(clip).toBeTruthy();
    const patch = await request.patch(`${API}/api/v1/projects/${ids.projectId}/clips/${clip.id}`, {
      data: { start_time: 1.25 },
    });
    expect(patch.ok()).toBeTruthy();
    const body = await patch.json();
    expect(body.start_time).toBeCloseTo(1.25);
  });

  test('zip checkboxes: no audio and no key when unchecked', async ({ request }) => {
    const ids = readIds();
    const res = await request.get(
      `${API}/api/v1/projects/${ids.projectId}/export?include_audio=false&include_xai_log=false`,
    );
    expect(res.ok()).toBeTruthy();
    const buf = Buffer.from(await res.body());
    expect(buf.subarray(0, 2).toString()).toBe('PK');
    const names = zipEntryNames(buf);
    expect(names.some((n) => /\.(wav|mp3|flac)$/i.test(n))).toBeFalsy();
    expect(names.some((n) => n.includes('xai_key') || n.includes('secrets'))).toBeFalsy();
    expect(names).not.toContain('xai_request_log.csv');
  });

  test('GPU free button shows no data on this box', async ({ page }) => {
    await page.goto('/settings', { waitUntil: 'networkidle' });
    await page.getByRole('button', { name: 'Free GPU memory' }).first().click();
    await expect(page.getByText('no data').first()).toBeVisible();
  });

  test('confirm dialog shows grok-4.3 tiers', async ({ page, request }) => {
    const ids = readIds();
    // The xAI module is off by default; the deep link (?confirm=1 from «О приложении») opens the
    // estimate/confirm dialog only when it is on. Nothing is sent: the test never confirms.
    expect((await request.patch(`${API}/api/v1/settings`, { data: { xai_enabled: true } })).ok()).toBeTruthy();
    try {
      await page.goto(`/project/${ids.projectId}?confirm=1`, { waitUntil: 'networkidle' });
      const dlg = page.getByTestId('xai-confirm-dialog');
      await expect(dlg).toBeVisible();
      await expect(dlg).toContainText(/grok-4\.3/);
      await expect(dlg).toContainText(/short context|1\.25/);
      await expect(dlg).toContainText(/docs\.x\.ai/);
      await expect(dlg).not.toContainText('12 450');
      await expect(dlg).not.toContainText('$0.07');
    } finally {
      await request.patch(`${API}/api/v1/settings`, { data: { xai_enabled: false } });
    }
  });

  test('?confirm=1 with the xAI module off says why instead of doing nothing', async ({ page }) => {
    const ids = readIds();
    await page.goto(`/project/${ids.projectId}?confirm=1`, { waitUntil: 'networkidle' });
    await expect(page.getByRole('alert')).toContainText('The auto-markup module is disabled');
    await expect(page.getByTestId('xai-confirm-dialog')).toHaveCount(0);
  });

  test('character profile exposes three voice modes', async ({ page }) => {
    const ids = readIds();
    await page.goto(`/project/${ids.projectId}/character/${ids.characterId}`, { waitUntil: 'networkidle' });
    // pc-run-fixes-6: the modes are a radio group with Russian names; the engine name stays as a caption.
    await expect(page.getByRole('radio', { name: /Preset voice.*CustomVoice/ })).toBeVisible();
    await expect(page.getByRole('radio', { name: /Voice from a sample.*Base clone/ })).toBeVisible();
    await expect(page.getByRole('radio', { name: /Voice from a description.*VoiceDesign/ })).toBeVisible();
    await page.getByRole('radio', { name: /Base clone/ }).click();
    // ui-production replaced the free-text «Референсное аудио (путь)» field with an upload
    // button + the reference transcript (pc-run-fixes-5 #7: the test still expected the old field).
    await expect(page.getByTestId('char-ref-pick')).toBeVisible();
    await expect(page.getByText('Recording transcript')).toBeVisible(); // pc-run-fixes-6: plain wording
  });

  test('timeline duration comes from clips and playhead starts at 0', async ({ page }) => {
    const ids = readIds();
    await page.goto(`/project/${ids.projectId}/timeline`, { waitUntil: 'networkidle' });
    await expect(page.getByTestId('mix-playhead')).toHaveText('00:00.000');
    const dur = await page.getByTestId('mix-duration').innerText();
    expect(dur).not.toBe('05:30.000');
  });

  test('character sidebar has no Piper or CPU 12%', async ({ page }) => {
    const ids = readIds();
    await page.goto(`/project/${ids.projectId}/character/${ids.characterId}`, { waitUntil: 'networkidle' });
    await expect(page.getByText('Piper TTS')).toHaveCount(0);
    await expect(page.getByText('Loading: 12%')).toHaveCount(0);
    await expect(page.getByText(/Engine:\s*mock/i)).toBeVisible();
    await expect(page.getByText('GPU: no data').first()).toBeVisible();
  });

  test('AboutFlow has no /project/cherry links', async ({ page }) => {
    await page.goto('/about', { waitUntil: 'networkidle' });
    const hrefs = await page.locator('a').evaluateAll((els) => els.map((e) => e.getAttribute('href') || ''));
    expect(hrefs.some((h) => h.includes('/project/cherry'))).toBeFalsy();
  });

  test('settings key status is not Ключ активен without a stored key', async ({ page }) => {
    await page.goto('/settings', { waitUntil: 'networkidle' });
    await expect(page.getByText('Key is active')).toHaveCount(0);
  });
});

function zipEntryNames(buf: Buffer): string[] {
  const names: string[] = [];
  let i = 0;
  while (i < buf.length - 46) {
    if (buf[i] === 0x50 && buf[i + 1] === 0x4b && buf[i + 2] === 0x01 && buf[i + 3] === 0x02) {
      const nameLen = buf.readUInt16LE(i + 28);
      const extra = buf.readUInt16LE(i + 30);
      const comment = buf.readUInt16LE(i + 32);
      names.push(buf.subarray(i + 46, i + 46 + nameLen).toString('utf8'));
      i += 46 + nameLen + extra + comment;
      continue;
    }
    if (buf[i] === 0x50 && buf[i + 1] === 0x4b && buf[i + 2] === 0x05 && buf[i + 3] === 0x06) break;
    i += 1;
  }
  return names;
}

