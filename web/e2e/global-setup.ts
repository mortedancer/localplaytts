import { writeFileSync } from 'node:fs';
import { API, IDS_PATH } from './ids';

const SCRIPT = `Сцена 1
Анна: Доброе утро, Иван. Сегодня тихий день.
Иван: Привет, Анна. Пойдём в сад.
Анна: Хорошо, я скоро буду.
`;

async function waitHealth(url: string, attempts = 80) {
  let last = '';
  for (let i = 0; i < attempts; i++) {
    try {
      const res = await fetch(url);
      if (res.ok) return;
      last = `${res.status}`;
    } catch (e) {
      last = e instanceof Error ? e.message : String(e);
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`API not ready at ${url}: ${last}`);
}

async function json(res: Response) {
  const text = await res.text();
  if (!res.ok) throw new Error(`${res.status} ${res.url}: ${text}`);
  return JSON.parse(text);
}

async function pollJob(jobId: string) {
  for (let i = 0; i < 80; i++) {
    const job = await json(await fetch(`${API}/api/v1/jobs/${jobId}`));
    if (job.status === 'done') return job;
    if (job.status === 'error' || job.status === 'cancelled') {
      throw new Error(`seed generate failed: ${job.status} ${job.error || ''}`);
    }
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error('seed generate timed out');
}

export default async function globalSetup() {
  await waitHealth(`${API}/api/v1/health`);
  const existing = (await json(await fetch(`${API}/api/v1/projects`))) as Array<{ id: string }>;
  for (const p of existing) {
    await fetch(`${API}/api/v1/projects/${p.id}?hard=true&confirm=true`, { method: 'DELETE' });
  }
  const project = await json(
    await fetch(`${API}/api/v1/projects`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: 'Вишнёвый сад' }),
    }),
  );
  const projectId = project.id as string;
  await json(
    await fetch(`${API}/api/v1/projects/${projectId}/import`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: new URLSearchParams({ text: SCRIPT, fmt: 'txt' }),
    }),
  );
  const [characters, scenes, lines] = await Promise.all([
    json(await fetch(`${API}/api/v1/projects/${projectId}/characters`)),
    json(await fetch(`${API}/api/v1/projects/${projectId}/scenes`)),
    json(await fetch(`${API}/api/v1/projects/${projectId}/lines`)),
  ]);
  const anna = (characters as Array<{ id: string; name: string }>).find((c) => c.name.includes('Анна')) || characters[0];
  if (anna) {
    await json(
      await fetch(`${API}/api/v1/projects/${projectId}/characters/${anna.id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          voice_profile: {
            mode: 'custom_voice',
            qwen_speaker: 'Ryan',
            name: 'Анна',
            voice_description: 'тёплый спокойный женский голос',
            reference_transcript: 'эталонная фраза для клона',
          },
        }),
      }),
    );
  }
  await json(
    await fetch(`${API}/api/v1/projects/${projectId}/mixes`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        master_volume: 1,
        normalize_lufs: -16,
        sample_rate: 24000,
        format: 'wav',
        ducking: true,
        ducking_db: -9,
      }),
    }),
  );
  const job = await json(
    await fetch(`${API}/api/v1/projects/${projectId}/generate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scope: 'project', target_ids: [], force: true }),
    }),
  );
  await pollJob(job.id);
  const ids = {
    projectId,
    projectName: project.name,
    characterId: anna?.id ?? '',
    characterName: anna?.name ?? '',
    sceneId: scenes[0]?.id ?? '',
    lineId: lines[0]?.id ?? '',
  };
  writeFileSync(IDS_PATH, JSON.stringify(ids, null, 2), 'utf8');
  console.log('e2e seeded', ids);
}
