import type { PointerEvent, MouseEvent } from 'react';
import type { AudioEngine } from '@/audio/types';
import type { Track, TrackClip } from '@/types/models';
import { rulerStep, secToPx } from '@/lib/timeline-math';
import ClipView from './Clip';

export default function Lane({
  track, duration, zoom, collapsed, selectedIds, engine, titleOf, onClipPointerDown, onClipClick, onClipDoubleClick, onClipContextMenu,
}: {
  track: Track;
  duration: number;
  zoom: number;
  collapsed: boolean;
  selectedIds: string[];
  engine: AudioEngine;
  titleOf: (c: TrackClip) => string;
  onClipPointerDown: (e: PointerEvent, clip: TrackClip, track: Track, mode: 'move' | 'trim-start' | 'trim-end' | 'fade-in' | 'fade-out') => void;
  onClipClick: (e: MouseEvent, clip: TrackClip) => void;
  onClipDoubleClick: (clip: TrackClip) => void;
  onClipContextMenu: (e: MouseEvent, clip: TrackClip) => void;
}) {
  const step = rulerStep(zoom);
  const width = Math.max(duration + step, 1) * zoom;
  const lines = [];
  for (let t = 0; t <= duration + step; t += step) lines.push(t);
  return (
    <div className={'lane' + (collapsed ? ' collapsed' : '')} data-testid={`lane-${track.id}`} data-track-id={track.id} style={{ width }}>
      {lines.map((t) => <i key={t} className="gridline" style={{ left: secToPx(t, zoom) }} />)}
      {(track.clips || []).map((c) => (
        <ClipView
          key={c.id}
          clip={c}
          track={track}
          title={titleOf(c)}
          selected={selectedIds.includes(c.id)}
          zoom={zoom}
          engine={engine}
          onPointerDown={(e, mode) => onClipPointerDown(e, c, track, mode)}
          onClick={(e) => onClipClick(e, c)}
          onDoubleClick={() => onClipDoubleClick(c)}
          onContextMenu={(e) => onClipContextMenu(e, c)}
        />
      ))}
    </div>
  );
}
