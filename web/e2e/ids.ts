import { readFileSync } from 'node:fs';

// pc-run-fixes-10: never default to the live 4120 (see playwright.config.ts)
export const API = process.env.E2E_API_URL || `http://127.0.0.1:${process.env.E2E_API_PORT || 5180}`;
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
