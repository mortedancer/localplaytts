/**
 * pc-run-fixes-8 #7: an open tab keeps its old bundle after the app was updated (the maintainer's tab ran
 * cd6e427 against a b454b5f API and never saw the price dialog). The API reports its build in
 * /health; when it differs from the build this bundle was made from, ask for a reload.
 */
import { useEffect, useState } from 'react';
import { API_BASE } from '@/api/base';

declare const __APP_BUILD__: string;
export const APP_BUILD: string = typeof __APP_BUILD__ !== 'undefined' ? __APP_BUILD__ : 'unknown';

export function buildsDiffer(mine: string, server: string | null | undefined): boolean {
  if (!server || server === 'unknown' || !mine || mine === 'unknown') return false;
  return mine.trim() !== server.trim();
}

export default function UpdateBanner({ intervalMs = 60_000 }: { intervalMs?: number }) {
  const [server, setServer] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    const check = async () => {
      try {
        const r = await fetch(`${API_BASE}/api/v1/health`, { cache: 'no-store' });
        const j = (await r.json()) as { build?: string };
        if (alive) setServer(j.build ?? null);
      } catch { /* offline: say nothing */ }
    };
    void check();
    const t = window.setInterval(check, intervalMs);
    const onFocus = () => { void check(); };
    window.addEventListener('focus', onFocus);
    return () => { alive = false; window.clearInterval(t); window.removeEventListener('focus', onFocus); };
  }, [intervalMs]);
  if (!buildsDiffer(APP_BUILD, server)) return null;
  return (
    <div className="update-banner" role="alert" data-testid="update-banner" data-build={APP_BUILD} data-server-build={server ?? ''}>
      <span>Приложение обновилось — перезагрузите страницу, иначе работает старая версия интерфейса.</span>
      <button type="button" className="btn sm primary" onClick={() => window.location.reload()} data-testid="update-reload">Перезагрузить</button>
    </div>
  );
}
