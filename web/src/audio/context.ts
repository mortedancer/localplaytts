/**
 * Thin AudioContext factory so tests can inject a fake (jsdom has no AudioContext /
 * OfflineAudioContext). Production uses the native constructor.
 */

export type AudioContextLike = Pick<
  AudioContext,
  | 'currentTime'
  | 'sampleRate'
  | 'state'
  | 'destination'
  | 'resume'
  | 'close'
  | 'decodeAudioData'
  | 'createBufferSource'
  | 'createGain'
  | 'createBiquadFilter'
  | 'createStereoPanner'
  | 'createAnalyser'
  | 'createChannelSplitter'
> & {
  createMediaStreamDestination?: AudioContext['createMediaStreamDestination'];
};

export type FetchFn = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;
export type RafFn = (cb: FrameRequestCallback) => number;
export type CafFn = (id: number) => void;

export interface AudioEngineDeps {
  createContext?: () => AudioContextLike;
  /** Optional (ui-integration): decoder that needs no user gesture, used only for waveform peaks. */
  createOfflineContext?: () => Pick<BaseAudioContext, 'decodeAudioData'> | null;
  fetch?: FetchFn;
  raf?: RafFn;
  caf?: CafFn;
}

const nativeCreate = (): AudioContextLike => new AudioContext();

let installed: AudioEngineDeps = {};

/** Test-only hook. `createAudioEngine()` stays callable with no arguments. */
export function setAudioEngineDeps(deps: AudioEngineDeps | null): void {
  installed = deps ?? {};
}

const nativeOffline = (): Pick<BaseAudioContext, 'decodeAudioData'> | null =>
  typeof OfflineAudioContext === 'function' ? new OfflineAudioContext(1, 1, 24000) : null;

export function resolveDeps(overrides?: AudioEngineDeps): Required<Pick<AudioEngineDeps, 'createContext' | 'fetch' | 'raf' | 'caf'>> & Pick<AudioEngineDeps, 'createOfflineContext'> {
  const merged = { ...installed, ...overrides };
  return {
    createOfflineContext: merged.createOfflineContext ?? (merged.createContext ? undefined : nativeOffline),
    createContext: merged.createContext ?? nativeCreate,
    fetch: merged.fetch ?? ((...args) => fetch(...args)),
    raf: merged.raf ?? ((cb) => (typeof requestAnimationFrame === 'function' ? requestAnimationFrame(cb) : (setTimeout(() => cb(Date.now()), 16) as unknown as number))),
    caf: merged.caf ?? ((id) => {
      if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(id);
      else clearTimeout(id);
    }),
  };
}

export function clickFadeSeconds(): number {
  return 0.008;
}
