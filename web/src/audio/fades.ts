/** Fade envelopes, equal-power pan and crossfade pairing. Pure — no Web Audio. */

export type FadeCurve = 'linear' | 'equal-power';

export function clamp(value: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, value));
}

/** Equal-power stereo gains for pan in [-1, 1]. */
export function panGains(pan: number): [number, number] {
  const p = clamp(pan, -1, 1);
  const angle = (p + 1) * (Math.PI / 4);
  return [Math.cos(angle), Math.sin(angle)];
}

/** Apply clip pan and track pan as a product of gains (not `track.pan || clip.pan`). */
export function combinedPanGains(clipPan: number, trackPan: number): [number, number] {
  const [cl, cr] = panGains(clipPan);
  const [tl, tr] = panGains(trackPan);
  return [cl * tl, cr * tr];
}

export function curveAt(x: number, curve: FadeCurve): number {
  const t = clamp(x, 0, 1);
  return curve === 'equal-power' ? Math.sin(t * Math.PI / 2) : t;
}

/** Gain at clip-local time `t` (seconds) for the given fade lengths and curves. */
export function fadeGain(
  t: number,
  duration: number,
  fadeIn: number,
  fadeOut: number,
  fadeInCurve: FadeCurve = 'linear',
  fadeOutCurve: FadeCurve = 'linear',
): number {
  if (duration <= 0) return 0;
  let g = 1;
  if (fadeIn > 0 && t < fadeIn) g *= curveAt(t / fadeIn, fadeInCurve);
  if (fadeOut > 0 && t > duration - fadeOut) g *= curveAt((duration - t) / fadeOut, fadeOutCurve);
  return g;
}

/** Sample a fade-in (0→1) or fade-out (1→0) curve into a Float32Array for setValueCurveAtTime. */
export function fadeCurveSamples(length: number, curve: FadeCurve, direction: 'in' | 'out'): Float32Array {
  const n = Math.max(2, length);
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const x = i / (n - 1);
    const g = curveAt(direction === 'in' ? x : 1 - x, curve);
    out[i] = g;
  }
  return out;
}

export interface ClipSpan {
  id: string;
  trackId: string;
  start: number;
  duration: number;
  fadeInMs: number;
  fadeOutMs: number;
}

export interface EffectiveFades {
  fadeIn: number;
  fadeOut: number;
  fadeInCurve: FadeCurve;
  fadeOutCurve: FadeCurve;
}

/**
 * Neighbouring clips on one track that overlap or sit closer than `crossfadeMs`
 * get an equal-power fade of length `crossfadeMs` (capped by overlap / clip length).
 */
export function effectiveFades(clips: ClipSpan[], crossfadeMs: number): Map<string, EffectiveFades> {
  const out = new Map<string, EffectiveFades>();
  for (const c of clips) {
    out.set(c.id, {
      fadeIn: Math.max(0, c.fadeInMs) / 1000,
      fadeOut: Math.max(0, c.fadeOutMs) / 1000,
      fadeInCurve: 'linear',
      fadeOutCurve: 'linear',
    });
  }
  const byTrack = new Map<string, ClipSpan[]>();
  for (const c of clips) {
    const arr = byTrack.get(c.trackId) ?? [];
    arr.push(c);
    byTrack.set(c.trackId, arr);
  }
  const xfS = Math.max(0, crossfadeMs) / 1000;
  for (const group of byTrack.values()) {
    group.sort((a, b) => a.start - b.start || a.id.localeCompare(b.id));
    for (let i = 0; i < group.length - 1; i++) {
      const a = group[i];
      const b = group[i + 1];
      const aEnd = a.start + a.duration;
      const gap = b.start - aEnd;
      if (xfS <= 0 || gap >= xfS) continue;
      let xf = xfS;
      if (gap < 0) xf = Math.min(xf, -gap);
      xf = Math.min(xf, a.duration, b.duration);
      if (xf <= 0) continue;
      const fa = out.get(a.id)!;
      const fb = out.get(b.id)!;
      fa.fadeOut = Math.max(fa.fadeOut, xf);
      fa.fadeOutCurve = 'equal-power';
      fb.fadeIn = Math.max(fb.fadeIn, xf);
      fb.fadeInCurve = 'equal-power';
    }
  }
  return out;
}

export const DUCK_ATTACK_S = 0.02;
export const DUCK_RELEASE_S = 0.25;

/** Piecewise ducking gain: `duckLin` during voice spans, 1 otherwise, with attack/release. */
export function duckGainAt(
  t: number,
  voiceSpans: Array<{ start: number; end: number }>,
  duckLin: number,
  attack = DUCK_ATTACK_S,
  release = DUCK_RELEASE_S,
): number {
  // Build the nearest "should be ducked" region, including release tail.
  let inVoice = false;
  let sinceEnd = Infinity;
  let sinceStart = Infinity;
  for (const s of voiceSpans) {
    if (t >= s.start && t < s.end) {
      inVoice = true;
      sinceStart = Math.min(sinceStart, t - s.start);
    } else if (t >= s.end) {
      sinceEnd = Math.min(sinceEnd, t - s.end);
    }
  }
  if (inVoice) {
    if (sinceStart < attack) {
      const x = sinceStart / attack;
      return 1 - (1 - duckLin) * x;
    }
    return duckLin;
  }
  if (sinceEnd < release) {
    const x = sinceEnd / release;
    return duckLin + (1 - duckLin) * x;
  }
  return 1;
}

export function dbToLin(db: number): number {
  return 10 ** (db / 20);
}
