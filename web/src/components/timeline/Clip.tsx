import { useEffect, useRef, useState } from 'react';
import type { PointerEvent, MouseEvent } from 'react';
import Waveform from '@/components/Waveform';
import type { AudioEngine } from '@/audio/types';
import type { Track, TrackClip, TrackType } from '@/types/models';
import { t as tu } from '@/i18n';

function seedOf(id: string): number {
  let n = 0;
  for (let i = 0; i < id.length; i++) n = (n * 33 + id.charCodeAt(i)) >>> 0;
  return n || 1;
}

function ClipWave({
  clipId, engine, color, envelope, width,
}: {
  clipId: string; engine: AudioEngine; color: string; envelope: TrackType; width: number;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [peaks, setPeaks] = useState<Float32Array | null>(null);
  useEffect(() => {
    const buckets = Math.max(16, Math.floor(width / 2));
    const read = () => setPeaks(engine.getPeaks(clipId, buckets));
    read();
    return engine.subscribe(read);
  }, [engine, clipId, width]);
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !peaks) return;
    const w = Math.max(1, Math.floor(width));
    const h = 28;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.floor(w * dpr);
    canvas.height = Math.floor(h * dpr);
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = color;
    const n = peaks.length / 2;
    const gap = w / Math.max(n, 1);
    for (let i = 0; i < n; i++) {
      const min = peaks[i * 2];
      const max = peaks[i * 2 + 1];
      const y1 = (1 - (max + 1) / 2) * h;
      const y2 = (1 - (min + 1) / 2) * h;
      ctx.fillRect(i * gap, Math.min(y1, y2), Math.max(1, gap - 0.6), Math.max(1, Math.abs(y2 - y1)));
    }
  }, [peaks, width, color]);
  if (!peaks) {
    const env = envelope === 'voice' ? 'speech' : envelope;
    return <Waveform seed={seedOf(clipId)} color={color} envelope={env} height={28} className="wave" />;
  }
  return <canvas ref={canvasRef} className="wave" data-peaks="real" style={{ width: '100%', height: 28 }} />;
}

export default function ClipView({
  clip, track, title, selected, zoom, engine, onPointerDown, onClick, onDoubleClick, onContextMenu,
}: {
  clip: TrackClip;
  track: Track;
  title: string;
  selected: boolean;
  zoom: number;
  engine: AudioEngine;
  onPointerDown: (e: PointerEvent, mode: 'move' | 'trim-start' | 'trim-end' | 'fade-in' | 'fade-out') => void;
  onClick: (e: MouseEvent) => void;
  onDoubleClick: () => void;
  onContextMenu: (e: MouseEvent) => void;
}) {
  const left = clip.start_time * zoom;
  const width = Math.max(8, clip.duration * zoom);
  const color = clip.color || track.color || '#8b7cf7';
  const m = clip.meta || {};
  const placeholder = !!m.cue_id && !clip.audio_path;
  const tip = m.cue_id
    ? [title, m.anchor?.text ? tu('t.7a69dd47dd', { p0: m.anchor.character ?? '', p1: m.anchor.text, p2: (m.anchor.offset_s ?? 0) >= 0 ? '+' : '', p3: (m.anchor.offset_s ?? 0).toFixed(2) }) : null,
       placeholder ? tu('s.099f199776') : null, m.license ? tu('t.4ba85690c4', { p0: m.license }) : null, m.credits || null].filter(Boolean).join('\n')
    : title;
  return (
    <div
      className={'clip' + (selected ? ' sel' : '') + (clip.muted ? ' muted' : '') + (placeholder ? ' placeholder' : '') + (m.cue_id ? ' cue' : '')}
      data-cue-id={m.cue_id || undefined}
      data-placeholder={placeholder ? '1' : undefined}
      data-loop={m.loop ? '1' : undefined}
      data-testid={`clip-${clip.id}`}
      data-clip-id={clip.id}
      data-muted={clip.muted ? '1' : '0'}
      data-start={clip.start_time}
      data-duration={clip.duration}
      style={placeholder ? { left, width, borderColor: color, color } : { left, width, background: color + 'cc', color: '#fff' }}
      title={tip}
      onClick={onClick}
      onDoubleClick={(e) => { e.stopPropagation(); onDoubleClick(); }}
      onContextMenu={onContextMenu}
      onPointerDown={(e) => onPointerDown(e, 'move')}
    >
      <div className="clip-body">
        <div className="cn" title={tip}>
          {m.loop && <span className="cue-badge" title={tu('s.098fdd456c')}>∞</span>}
          {(m.duck_under?.length ?? 0) > 0 && <span className="cue-badge" title={tu('s.a8ec84504f')}>↓{Math.abs(m.duck_db ?? -9)} {tu('s.ee7194d258')}</span>}
          {title}
        </div>
        {placeholder
          ? <div className="cue-placeholder" data-testid={`cue-placeholder-${m.cue_id}`}>{tu('s.decd470b8a')} {m.missing_file ? tu('s.1cb8f0f067') : ''}</div>
          : <ClipWave clipId={clip.id} engine={engine} color="#fff" envelope={track.type} width={width} />}
      </div>
      <div className="trim start" data-testid={`clip-${clip.id}-trim-start`} onPointerDown={(e) => { e.stopPropagation(); onPointerDown(e, 'trim-start'); }} />
      <div className="trim end" data-testid={`clip-${clip.id}-trim-end`} onPointerDown={(e) => { e.stopPropagation(); onPointerDown(e, 'trim-end'); }} />
      <div className="fade-h in" data-testid={`clip-${clip.id}-fade-in`} title="Fade in" onPointerDown={(e) => { e.stopPropagation(); onPointerDown(e, 'fade-in'); }} />
      <div className="fade-h out" data-testid={`clip-${clip.id}-fade-out`} title="Fade out" onPointerDown={(e) => { e.stopPropagation(); onPointerDown(e, 'fade-out'); }} />
    </div>
  );
}
