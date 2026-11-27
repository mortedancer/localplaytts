/** Deterministic fake waveform samples for the mixer and players (no audio decode). */

export function mulberry32(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function waveformSamples(seed: number, count: number, envelope: 'speech' | 'music' | 'sfx' | 'atmosphere' | 'master' = 'speech'): number[] {
  const rand = mulberry32(seed || 1);
  const out: number[] = [];
  for (let i = 0; i < count; i++) {
    const t = i / Math.max(1, count - 1);
    let env = 1;
    if (envelope === 'speech') {
      const syllables = 0.55 + 0.45 * Math.abs(Math.sin(t * Math.PI * 8 + seed));
      const gaps = Math.sin(t * Math.PI * 3 + seed * 0.2) > -0.7 ? 1 : 0.15;
      env = syllables * gaps * (0.2 + 0.8 * Math.sin(t * Math.PI));
    } else if (envelope === 'music') {
      env = 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(t * Math.PI * 2)) * (0.7 + 0.3 * Math.sin(t * Math.PI * 11));
    } else if (envelope === 'sfx') {
      env = Math.pow(rand(), 0.45) * (0.4 + 0.6 * Math.abs(Math.sin(t * Math.PI * 5)));
    } else if (envelope === 'atmosphere') {
      env = 0.25 + 0.35 * Math.sin(t * Math.PI * 2) * Math.sin(t * Math.PI * 0.5 + 1);
    } else {
      env = 0.5 + 0.5 * Math.abs(Math.sin(t * Math.PI * 4));
    }
    out.push(Math.min(1, Math.max(0.04, env * (0.55 + 0.45 * rand()))));
  }
  return out;
}

export function drawWaveform(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  samples: number[],
  color: string,
  options: { align?: 'center' | 'bottom'; progress?: number; dim?: string } = {},
): void {
  const { align = 'center', progress = -1, dim } = options;
  const mid = height / 2;
  const barW = Math.max(1, width / samples.length);
  ctx.clearRect(0, 0, width, height);
  for (let i = 0; i < samples.length; i++) {
    const x = i * barW;
    const amp = samples[i] * (align === 'center' ? height * 0.86 : height * 0.9);
    const played = progress >= 0 && i / samples.length <= progress;
    ctx.fillStyle = played && dim ? dim : color;
    if (align === 'center') {
      const y = mid - amp / 2;
      ctx.fillRect(x, y, Math.max(1, barW - 0.6), Math.max(1, amp));
    } else {
      ctx.fillRect(x, height - amp, Math.max(1, barW - 0.6), amp);
    }
  }
}


/** Draw a real waveform from min/max pairs (length 2 * buckets). Fallback: amplitude list. */
export function drawPeaks(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  peaks: ArrayLike<number>,
  color: string,
  options: { progress?: number; dim?: string } = {},
): void {
  const { progress = -1, dim } = options;
  const mid = height / 2;
  const isPairs = peaks.length >= 2 && (peaks.length % 2 === 0);
  const buckets = isPairs ? peaks.length / 2 : peaks.length;
  if (buckets <= 0 || width <= 0) {
    ctx.clearRect(0, 0, width, height);
    return;
  }
  const barW = Math.max(1, width / buckets);
  ctx.clearRect(0, 0, width, height);
  for (let i = 0; i < buckets; i++) {
    const played = progress >= 0 && i / buckets <= progress;
    ctx.fillStyle = played && dim ? dim : color;
    const x = i * barW;
    if (isPairs) {
      const mn = peaks[i * 2];
      const mx = peaks[i * 2 + 1];
      const y1 = mid - mx * mid;
      const y2 = mid - mn * mid;
      const top = Math.min(y1, y2);
      const h = Math.max(1, Math.abs(y2 - y1));
      ctx.fillRect(x, top, Math.max(1, barW - 0.6), h);
    } else {
      const amp = Math.abs(peaks[i]) * height * 0.86;
      ctx.fillRect(x, mid - amp / 2, Math.max(1, barW - 0.6), Math.max(1, amp));
    }
  }
}
