/**
 * Voice avatars: upload in the library, assign to a role, the role shows the
 * voice photo (until it has its own). Screenshots at 1440 and 390.
 */
import { test, expect, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { API } from './ids';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FIX = path.resolve(HERE, '..', '..', 'tests', 'fixtures', 'voice_avatars');
const H = { 'Content-Type': 'application/json' };
const SHOTS = process.env.PC10_SHOT_DIR || '/workspace/drama/ui_plan/pc10_shots';

async function j<T = Record<string, unknown>>(p: string, init?: RequestInit): Promise<T> {
  const r = await fetch(API + p, init);
  if (!r.ok) throw new Error(`${p}: HTTP ${r.status} ${await r.text()}`);
  return (await r.json()) as T;
}

async function shot(page: Page, name: string) {
  fs.mkdirSync(SHOTS, { recursive: true });
  await page.waitForTimeout(250);
  await page.screenshot({ path: path.join(SHOTS, `${name}_${page.viewportSize()!.width}.png`), fullPage: false });
}

let pid = '';
let cid = '';
let cname = '';
let vid = '';

test.beforeAll(async () => {
  const proj = await j<{ id: string }>('/api/v1/projects', { method: 'POST', headers: H, body: JSON.stringify({ name: `Аватары ${Date.now() % 100000}` }) });
  pid = proj.id;
  const fd = new FormData();
  fd.set('text', 'Сцена 1\nАнна: Доброе утро. Чайник вскипел.\n');
  fd.set('fmt', 'txt');
  await fetch(`${API}/api/v1/projects/${pid}/import`, { method: 'POST', body: fd });
  const ch = (await j<Array<{ id: string; name: string }>>(`/api/v1/projects/${pid}/characters`))[0];
  cid = ch.id;
  cname = ch.name;
  const voice = await j<{ id: string }>('/api/v1/voice-editor/voices', {
    method: 'POST', headers: H,
    body: JSON.stringify({ params: { name: 'Кира — тёплая', gender: 'female', engine: 'fish', description: 'молодая женщина, тёплый голос' } }),
  });
  vid = voice.id;
});

test('upload in the library, assign, the role and the line card show the photo', async ({ page }) => {
  await page.goto(`/voices?project=${pid}`);
  await expect(page.getByTestId('voice-libraries')).toBeVisible();
  const file = page.getByTestId(`vcard-avatar-file-${vid}`);
  await file.setInputFiles(path.join(FIX, 'red.png'));
  await expect(page.getByTestId(`vcard-avatar-img-${vid}`)).toHaveAttribute('src', /\/avatar/);
  await shot(page, '04_voice_avatar_library');

  await j(`/api/v1/voice-editor/voices/${vid}/assign`, {
    method: 'POST', headers: H,
    body: JSON.stringify({ project_id: pid, character_ids: [cid] }),
  });

  await page.goto(`/project/${pid}/character/${cid}`);
  await expect(page.getByTestId('char-avatar-img')).toHaveAttribute('src', /\/avatar/);
  await expect(page.getByTestId('character-page')).toContainText('voice photo');
  await shot(page, '04_voice_avatar_role');

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByTestId('char-avatar-img')).toBeVisible();
  await shot(page, '04_voice_avatar_role');

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/project/${pid}`);
  await expect(page.getByTestId(`char-avatar-${cname}`)).toHaveAttribute('src', /\/avatar/);
  const lineAv = page.locator('[data-testid^="line-avatar-"]').first();
  await expect(lineAv).toHaveAttribute('src', /\/avatar/);
  await shot(page, '04_voice_avatar_editor');

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByTestId(`char-avatar-${cname}`)).toBeVisible();
  await shot(page, '04_voice_avatar_editor');

  // own override
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/project/${pid}/character/${cid}`);
  await page.getByTestId('char-avatar-file').setInputFiles(path.join(FIX, 'blue.jpg'));
  await expect(page.getByText('the character’s own photo')).toBeVisible();
  const srcAfter = await page.getByTestId('char-avatar-img').getAttribute('src');
  expect(srcAfter).toMatch(/\/characters\/.*\/avatar/);
});
