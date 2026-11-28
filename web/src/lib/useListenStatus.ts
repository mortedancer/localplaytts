/**
 * §13.6 #3: a cold first preview took 63–87 s behind a bare «Preparing the sample…». While a preview
 * is being made: elapsed seconds, and «Loading the model …» when the engine reports loading.
 */
import { useEffect, useState } from 'react';
import { getEngineState, type EngineState } from '@/api/production';
import { t as tu } from '@/i18n';

export function listenLabel(sec: number, engine: EngineState | null): string {
  if (engine?.state === 'loading') {
    const t = Math.max(sec, Math.round(engine.elapsed_s ?? 0));
    return tu('t.1bf91624a3', { p0: engine.mode ? tu('t.1f6c88fe38', { p0: engine.mode === 'custom_voice' ? tu('s.98f9a2e227') : engine.mode === 'clone' ? tu('s.dabb6636fb') : engine.mode === 'voice_design' ? tu('s.4cab979593') : engine.mode }) : '', p1: t });
  }
  return sec > 0 ? tu('t.cecb5d077d', { p0: sec }) : tu('s.7d2cb0092b');
}

export function useListenStatus(busy: boolean): string {
  const [sec, setSec] = useState(0);
  const [engine, setEngine] = useState<EngineState | null>(null);
  useEffect(() => {
    if (!busy) { setSec(0); setEngine(null); return; }
    const start = Date.now();
    let alive = true;
    const tick = () => {
      setSec(Math.floor((Date.now() - start) / 1000));
      getEngineState().then((e) => { if (alive) setEngine(e); }).catch(() => undefined);
    };
    tick();
    const t = window.setInterval(tick, 1000);
    return () => { alive = false; window.clearInterval(t); };
  }, [busy]);
  return listenLabel(sec, engine);
}
