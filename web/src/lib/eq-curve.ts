/** Approximate 3-band EQ magnitude (dB): low shelf 200 Hz, peak 1 kHz, high shelf 8 kHz. */
export function eqGainDb(freq: number, low: number, mid: number, high: number): number {
  const f = Math.max(20, freq);
  const lowShelf = low / (1 + (f / 200) ** 2);
  const x = f / 1000;
  const peak = mid / (1 + (0.7 * (x - 1 / x)) ** 2);
  const highShelf = high / (1 + (8000 / f) ** 2);
  return lowShelf + peak + highShelf;
}

export function eqCurvePoints(low: number, mid: number, high: number, n = 64): { f: number; db: number }[] {
  const out = [];
  const logMin = Math.log10(20);
  const logMax = Math.log10(20000);
  for (let i = 0; i < n; i++) {
    const f = 10 ** (logMin + (logMax - logMin) * (i / (n - 1)));
    out.push({ f, db: eqGainDb(f, low, mid, high) });
  }
  return out;
}

export function fadePath(kind: 'in' | 'out', width: number, height: number): string {
  if (kind === 'in') {
    return `M 0 ${height} C ${width * 0.45} ${height}, ${width * 0.55} 2, ${width} 2 L ${width} ${height} Z`;
  }
  return `M 0 2 C ${width * 0.45} 2, ${width * 0.55} ${height}, ${width} ${height} L 0 ${height} Z`;
}
