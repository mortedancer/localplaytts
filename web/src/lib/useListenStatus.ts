/**
 * §13.6 #3: a cold first preview took 63–87 s behind a bare «Готовлю образец…». While a preview
 * is being made: elapsed seconds, and «Загружаю модель …» when the engine reports loading.
 */
import { useEffect, useState } from 'react';
import { getEngineState, type EngineState } from '@/api/production';

export function listenLabel(sec: number, engine: EngineState | null): string {
  if (engine?.state === 'loading') {
    const t = Math.max(sec, Math.round(engine.elapsed_s ?? 0));
    return `Загружаю модель${engine.mode ? ` (${engine.mode === 'custom_voice' ? 'готовые голоса' : engine.mode === 'clone' ? 'клон' : engine.mode === 'voice_design' ? 'по описанию' : engine.mode})` : ''}… ${t} с — первый раз до 1,5 мин`;
  }
  return sec > 0 ? `Готовлю… ${sec} с` : 'Готовлю…';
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
