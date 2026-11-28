/** [ui-base contract] React binding. Stream 01 may optimise, signature stays. */
import { useEffect, useMemo, useSyncExternalStore } from 'react';
import { createAudioEngine } from './engine';
import type { AudioEngine, EngineSnapshot } from './types';

export function useAudioEngine(): { engine: AudioEngine; snap: EngineSnapshot } {
  const engine = useMemo(() => createAudioEngine(), []);
  useEffect(() => () => engine.dispose(), [engine]);
  const snap = useSyncExternalStore(
    (l) => engine.subscribe(l),
    () => engine.getPublishedSnapshot?.() ?? engine.getSnapshot(),
  );
  return { engine, snap };
}
