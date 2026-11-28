import '@testing-library/jest-dom/vitest';

// pc-run-fixes-10 (review): Node ≥ 25 ships its own global `localStorage` that is
// unusable without --localstorage-file and shadows jsdom's — tests then fail with
// «localStorage is not defined / getItem is not a function». Give them a working in-memory one.
function memoryStorage(): Storage {
  const m = new Map<string, string>();
  return {
    get length() { return m.size; },
    clear: () => m.clear(),
    getItem: (k: string) => (m.has(k) ? (m.get(k) as string) : null),
    key: (i: number) => [...m.keys()][i] ?? null,
    removeItem: (k: string) => { m.delete(k); },
    setItem: (k: string, v: string) => { m.set(k, String(v)); },
  };
}
for (const name of ['localStorage', 'sessionStorage'] as const) {
  let ok = false;
  try {
    const s = (globalThis as Record<string, unknown>)[name] as Storage | undefined;
    s?.setItem('__probe', '1');
    ok = s?.getItem('__probe') === '1';
    s?.removeItem('__probe');
  } catch { ok = false; }
  if (!ok) {
    const st = memoryStorage();
    Object.defineProperty(globalThis, name, { value: st, configurable: true, writable: true });
    if (typeof window !== 'undefined') Object.defineProperty(window, name, { value: st, configurable: true, writable: true });
  }
}

import { beforeEach } from 'vitest';
import { setActiveLocale } from '@/i18n';

/** Default UI locale is English (SPEC §3.5). Tests that need Russian call setActiveLocale('ru'). */
beforeEach(() => {
  setActiveLocale('en');
});
