import { useRef, useState } from 'react';
import { ICloud, ICrown, IMic, IMore, IMusic } from '@/components/Icons';
import { linearToDb } from '@/lib/format';
import type { Track, TrackType } from '@/types/models';
import { t as tu } from '@/i18n';

const ICONS: Record<TrackType, typeof IMic> = {
  voice: IMic, music: IMusic, sfx: IMusic, atmosphere: ICloud, master: ICrown,
};

export default function TrackHeader({
  track, collapsed, onPatch, onRename, onDelete, onColor, menuOpen, onMenu,
}: {
  track: Track;
  collapsed: boolean;
  onPatch: (patch: Partial<Track>) => void;
  onRename: (name: string) => void;
  onDelete: () => void;
  onColor: (color: string) => void;
  menuOpen: boolean;
  onMenu: () => void;
}) {
  const Icon = ICONS[track.type] || IMic;
  const [editing, setEditing] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const empty = (track.clips || []).length === 0;
  const db = linearToDb(track.volume ?? 1);
  return (
    <div className={'track-row' + (collapsed ? ' collapsed' : '')} data-testid={`track-${track.id}`} style={{ borderLeft: `3px solid ${track.color || '#8b7cf7'}` }}>
      <span className="card-ico" style={{ background: (track.color || '#8b7cf7') + '33', color: track.color || '#8b7cf7' }}><Icon size={14} /></span>
      <div className="meta">
        {editing ? (
          <input
            ref={inputRef}
            className="name-input"
            data-testid={`track-${track.id}-name`}
            defaultValue={track.name}
            autoFocus
            onBlur={(e) => { setEditing(false); onRename(e.target.value.trim() || track.name); }}
            onKeyDown={(e) => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur(); if (e.key === 'Escape') setEditing(false); }}
          />
        ) : (
          <div className="name" title={track.name} onDoubleClick={() => setEditing(true)}>{track.name}</div>
        )}
        <div className="toggles">
          <button type="button" className={'ms' + (track.muted ? ' on' : '')} data-testid={`track-${track.id}-mute`} onClick={() => onPatch({ muted: !track.muted })} title={track.muted ? tu('s.a56ba231f3') : tu('s.dce62c6762')}>M</button>
          <button type="button" className={'ms' + (track.solo ? ' on' : '')} data-testid={`track-${track.id}-solo`} onClick={() => onPatch({ solo: !track.solo })} title={track.solo ? tu('s.5c0ce84864') : tu('s.83ef5a4169')}>S</button>
          <input className="vol tl-range" data-testid={`track-${track.id}-volume`} type="range" min={-24} max={6} step={0.5} value={Math.max(-24, Math.min(6, db))} onChange={(e) => onPatch({ volume: Math.pow(10, +e.target.value / 20) })} title={tu('s.5a82e88511')} />
          <span className="db">{db.toFixed(1)} {tu('s.ee7194d258')}</span>
          <input className="pan tl-range" data-testid={`track-${track.id}-pan`} type="range" min={-1} max={1} step={0.05} value={track.pan ?? 0} onChange={(e) => onPatch({ pan: +e.target.value })} title={tu('s.af97ed6530')} />
          <button type="button" className="icon-btn" data-testid={`track-${track.id}-more`} onClick={onMenu} title={tu('s.be56d78f58')}><IMore size={14} /></button>
        </div>
      </div>
      {menuOpen && (
        <div className="ctx-menu" style={{ position: 'absolute', left: 200, zIndex: 20 }} data-testid={`track-${track.id}-menu`}>
          <button type="button" onClick={() => { setEditing(true); onMenu(); }}>{tu('s.715e8f0c32')}</button>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '8px 10px' }}>{tu('s.84b22ed2aa')}<input type="color" data-testid={`track-${track.id}-color`} value={track.color || '#8b7cf7'} onChange={(e) => onColor(e.target.value)} />
          </label>
          <button type="button" data-testid={`track-${track.id}-delete`} data-action="delete-track" disabled={!empty} title={empty ? tu('s.cdf660709f') : tu('s.fd572fa16a')} onClick={() => { if (empty) onDelete(); }}>{tu('s.cdf660709f')}</button>
        </div>
      )}
    </div>
  );
}
