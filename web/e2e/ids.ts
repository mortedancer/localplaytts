import { readFileSync } from 'node:fs';

export const API = process.env.E2E_API_URL || 'http://127.0.0.1:4120';
export const IDS_PATH = process.env.E2E_IDS_PATH || '/tmp/drama-e2e-ids.json';

export interface E2eIds {
  projectId: string;
  projectName: string;
  characterId: string;
  characterName: string;
  sceneId: string;
  lineId: string;
}

export function readIds(): E2eIds {
  return JSON.parse(readFileSync(IDS_PATH, 'utf8')) as E2eIds;
}
