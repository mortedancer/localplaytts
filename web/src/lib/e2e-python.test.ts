import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { resolveE2EPython } from '../../e2e/e2e-python';

// pc-run-fixes-10 (review): the venv layout differs on Windows (.venv\Scripts\python.exe)
const WIN = process.platform === 'win32';
const VENV_PY = path.join('/wt', '.venv', WIN ? 'Scripts' : 'bin', WIN ? 'python.exe' : 'python');

describe('E2E_PYTHON fallback (§13.6 #8)', () => {
  it('env wins, then the worktree .venv, then the box venv', () => {
    expect(resolveE2EPython('/wt', { E2E_PYTHON: '/x/py' }, () => false)).toBe('/x/py');
    expect(resolveE2EPython('/wt', {}, (p) => p === VENV_PY)).toBe(VENV_PY);
    expect(resolveE2EPython('/wt', {}, (p) => p.startsWith('/workspace/drama/'))).toBe('/workspace/drama/.venv/bin/python');
  });
});
