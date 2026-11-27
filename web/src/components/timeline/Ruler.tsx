import type { PointerEvent } from 'react';
import { formatClock } from '@/lib/format';
import { rulerMarks, rulerStep, secToPx } from '@/lib/timeline-math';

export default function Ruler({
  duration, zoom, onSeek,
}: {
  duration: number;
  zoom: number;
  onSeek: (sec: number, scrubbing: boolean) => void;
}) {
  const step = rulerStep(zoom);
  const marks = rulerMarks(duration, step);
  const width = Math.max(duration + step, 1) * zoom;
  function timeAt(e: PointerEvent<HTMLDivElement>) {
    const r = e.currentTarget.getBoundingClientRect();
    const x = e.clientX - r.left; // ruler is inside scrolled content, left is content-relative visible edge... 
    // The ruler is as wide as the content and sits inside the scrolled element, so getBoundingClientRect().left already accounts for scroll.
    return Math.max(0, x / zoom);
  }
  return (
    <div
      className="time-ruler"
      data-testid="ruler"
      style={{ width, height: 28 }}
      onPointerDown={(e) => {
        (e.currentTarget as HTMLDivElement).setPointerCapture(e.pointerId);
        onSeek(timeAt(e), false);
      }}
      onPointerMove={(e) => {
        if (e.buttons) onSeek(timeAt(e), true);
      }}
    >
      {marks.map((t) => (
        <span key={t} className="mark" style={{ left: secToPx(t, zoom) }}>{formatClock(t, t < 10 && step < 1 ? 1 : 0)}</span>
      ))}
    </div>
  );
}
