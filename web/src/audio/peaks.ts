/** min/max peak buckets from decoded PCM. Length of the result is 2 * buckets. */

export function computePeaks(
  channels: ArrayLike<number> | Array<ArrayLike<number>>,
  buckets: number,
): Float32Array {
  const isChannelList = Array.isArray(channels) && typeof (channels as unknown as number[])[0] !== 'number';
  const list: Array<ArrayLike<number>> = isChannelList
    ? (channels as Array<ArrayLike<number>>)
    : [channels as ArrayLike<number>];
  const n = list[0]?.length ?? 0;
  const out = new Float32Array(Math.max(0, buckets) * 2);
  if (n <= 0 || buckets <= 0) return out;
  const width = n / buckets;
  for (let b = 0; b < buckets; b++) {
    const i0 = Math.floor(b * width);
    const i1 = Math.max(i0 + 1, Math.min(n, Math.floor((b + 1) * width)));
    let mn = 1;
    let mx = -1;
    const chN = list.length;
    for (let i = i0; i < i1; i++) {
      let s = 0;
      for (let c = 0; c < chN; c++) s += list[c][i] ?? 0;
      s /= chN;
      if (s < mn) mn = s;
      if (s > mx) mx = s;
    }
    out[b * 2] = mn;
    out[b * 2 + 1] = mx;
  }
  return out;
}

/** Collapse min/max pairs to 0..1 amplitudes for the seed-style drawer. */
export function peaksToAmplitudes(peaks: ArrayLike<number>): number[] {
  const n = Math.floor(peaks.length / 2);
  const out: number[] = [];
  for (let i = 0; i < n; i++) {
    const mn = peaks[i * 2];
    const mx = peaks[i * 2 + 1];
    out.push(Math.min(1, Math.max(0, Math.max(Math.abs(mn), Math.abs(mx)))));
  }
  return out;
}
