import { expect, test } from '@playwright/test';

const pid = process.env.E2E_PROJECT_ID;
if (!pid) throw new Error('E2E_PROJECT_ID is not set');

test.describe('dev audio engine', () => {
  test('playhead advances, meters react, pause freezes, stop resets', async ({ page }) => {
    await page.goto(`/dev/audio/${pid}`);
    await expect(page.getByTestId('audio-transport')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Воспроизвести' })).toBeEnabled({ timeout: 20_000 });

    await page.getByRole('button', { name: 'Воспроизвести' }).click();
    // play() creates the AudioContext, decodes clips, then starts; wait until the playhead actually moves.
    await expect.poll(async () => parseClock(await page.getByTestId('mix-playhead').innerText()), { timeout: 10_000 }).toBeGreaterThan(0.05);
    await page.waitForTimeout(2000);
    const pos = await page.getByTestId('mix-playhead').innerText();
    const seconds = parseClock(pos);
    expect(seconds, `position after 2s of playback was ${pos}`).toBeGreaterThanOrEqual(1.5);

    const meters = await page.evaluate(() => {
      const eng = window.__dramaEngine;
      return eng ? eng.getMeters() : { l: -Infinity, r: -Infinity };
    });
    expect(meters.l).toBeGreaterThan(-60);

    await page.getByRole('button', { name: 'Пауза' }).click();
    const paused = parseClock(await page.getByTestId('mix-playhead').innerText());
    await page.waitForTimeout(1000);
    const still = parseClock(await page.getByTestId('mix-playhead').innerText());
    expect(Math.abs(still - paused)).toBeLessThan(0.15);

    await page.getByRole('button', { name: 'Стоп' }).click();
    const stopped = parseClock(await page.getByTestId('mix-playhead').innerText());
    expect(stopped).toBeLessThan(0.05);
  });
});

function parseClock(text: string): number {
  const m = text.trim().match(/(\d+):(\d+)\.(\d+)/);
  if (!m) return 0;
  return Number(m[1]) * 60 + Number(m[2]) + Number(`0.${m[3]}`);
}
