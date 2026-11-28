/**
 * §13.6 #8: which Python the scenario e2e runs its helpers with.
 * E2E_PYTHON wins. Otherwise the worktree's own .venv (the maintainer's PC, any checkout); the box-wide
 * venv is only a last resort.
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');

export function e2ePythonCandidates(root = ROOT, env: NodeJS.ProcessEnv = process.env): string[] {
  const win = process.platform === 'win32';
  return [
    env.E2E_PYTHON || '',
    path.join(root, '.venv', win ? 'Scripts' : 'bin', win ? 'python.exe' : 'python'),
    '/workspace/drama/.venv/bin/python',
  ].filter(Boolean);
}

export function resolveE2EPython(root = ROOT, env: NodeJS.ProcessEnv = process.env, exists: (p: string) => boolean = fs.existsSync): string {
  const c = e2ePythonCandidates(root, env);
  if (env.E2E_PYTHON) return env.E2E_PYTHON;
  return c.find((p) => exists(p)) ?? c[0];
}
