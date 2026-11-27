import { useEffect, useRef } from 'react';
import { drawPeaks, drawWaveform, waveformSamples } from '@/lib/waveform';

type Envelope = 'speech' | 'music' | 'sfx' | 'atmosphere' | 'master';

/**
 * Static fake waveform. The canvas is laid out at `width: 100%` of its container
 * and only its *backing store* is sized from the measured CSS width, so drawing
 * never changes the layout. (Before: the canvas got `style.width = parent.clientWidth`,
 * which includes the card padding -> the 1fr grid cell grew -> ResizeObserver fired
 * again -> the wave kept stretching past the card edge.)
 */
export default function Waveform({
  seed = 1,
  peaks,
  color = '#C4B5FD',
  envelope = 'speech',
  height = 36,
  progress = -1,
  className,
}: {
  seed?: number;
  /** Real min/max pairs from AudioEngine.getPeaks (length 2 * buckets). */
  peaks?: Float32Array | number[];
  color?: string;
  envelope?: Envelope;
  height?: number;
  progress?: number;
  className?: string;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const widthRef = useRef(0);
  const progressRef = useRef(progress);
  const paintRef = useRef<() => void>(() => {});

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    let samples: number[] = [];
    let samplesFor = -1;
    const paint = () => {
      const w = widthRef.current;
      if (w <= 0) return;
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const bw = Math.floor(w * dpr);
      const bh = Math.floor(height * dpr);
      if (canvas.width !== bw) canvas.width = bw;
      if (canvas.height !== bh) canvas.height = bh;
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      if (peaks && peaks.length) {
        drawPeaks(ctx, w, height, peaks, color, { progress: progressRef.current, dim: shade(color, 0.4) });
        return;
      }
      if (samplesFor !== w) {
        samples = waveformSamples(seed, Math.max(16, Math.floor(w / 3)), envelope);
        samplesFor = w;
      }
      drawWaveform(ctx, w, height, samples, color, { progress: progressRef.current, dim: shade(color, 0.4) });
    };
    paintRef.current = paint;
    const measure = () => {
      // CSS width of the canvas itself (100% of the container's content box).
      const w = Math.max(0, Math.floor(canvas.getBoundingClientRect().width || canvas.clientWidth || 0));
      if (w === widthRef.current) return; // no layout change -> nothing to redraw
      widthRef.current = w;
      paint();
    };
    widthRef.current = 0;
    measure();
    if (typeof ResizeObserver === 'undefined') return;
    const obs = new ResizeObserver(() => measure());
    obs.observe(canvas);
    return () => obs.disconnect();
  }, [seed, peaks, color, envelope, height]);

  // Playback progress only recolours bars; it never re-measures or resizes.
  useEffect(() => {
    progressRef.current = progress;
    paintRef.current();
  }, [progress]);

  return (
    <canvas
      ref={ref}
      className={className}
      aria-hidden
      style={{ display: 'block', width: '100%', maxWidth: '100%', minWidth: 0, height }}
    />
  );
}

function shade(hex: string, a: number): string {
  const m = hex.replace('#', '');
  const n = parseInt(m.length === 3 ? m.split('').map((c) => c + c).join('') : m, 16);
  const r = (n >> 16) & 255;
  const g = (n >> 8) & 255;
  const b = n & 255;
  return `rgba(${r},${g},${b},${a})`;
}
