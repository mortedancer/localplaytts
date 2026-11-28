import { Link } from 'react-router-dom';
import { LogoMark, IPlay, IPause, IStop, IZoom, IUndo, IExport, ISettings, IMore } from '@/components/Icons';
import { appNav, ThemeToggle } from '@/components/Chrome';
import type { SnapMode } from '@/store/mixer';
import { t as tu } from '@/i18n';

export default function TransportBar({
  projectId, playing, zoomPct, snap, crossfadeMs, canUndo, canRedo, undoLabel,
  moreOpen, onToggleMore,
  onPlay, onStop, onZoomOut, onZoomIn, onFit, onSnap, onCrossfade, onUndo, onRedo,
  onExport, onMixSettings, onRelayout, atStart = false,
}: {
  projectId: string;
  playing: boolean;
  zoomPct: number;
  snap: SnapMode;
  crossfadeMs: number;
  canUndo: boolean;
  canRedo: boolean;
  undoLabel: string | null;
  moreOpen: boolean;
  onToggleMore: () => void;
  onPlay: () => void;
  onStop: () => void;
  onZoomOut: () => void;
  onZoomIn: () => void;
  onFit: () => void;
  onSnap: (s: SnapMode) => void;
  onCrossfade: (ms: number) => void;
  onUndo: () => void;
  onRedo: () => void;
  onExport: () => void;
  onMixSettings: () => void;
  onRelayout: () => void;
  /** ui-integration: playhead parked at 0 and not playing — Stop has nothing to do. */
  atStart?: boolean;
}) {
  return (
    <header className="mixer-header">
      <Link to={`/project/${projectId}`} className="brand">
        <LogoMark />
        <div>
          <div className="title">LocalPlayTTS</div>
          <div className="sub">{tu('s.04378f5b37')}</div>
        </div>
      </Link>
      <div className="transport" onMouseDown={(e) => e.stopPropagation()}>
        {/* pc-run-fixes-6 (review #12): an explicit way back to the lines of this play */}
        <Link to={`/project/${projectId}`} className="btn sm ghost" data-testid="timeline-back-project">{tu('s.11d68117e0')}</Link>
        <button type="button" className="btn sm" data-testid="transport-play" onClick={onPlay}>
          {playing ? <><IPause size={12} /> {tu('s.03498e395a')}</> : <><IPlay size={12} /> {tu('s.edf6515d2e')}</>}
        </button>
        <button type="button" className="btn sm" data-testid="transport-stop" onClick={onStop} disabled={atStart && !playing} title={atStart && !playing ? tu('s.6338f817d7') : tu('s.4e3ee434ab')}>
          <IStop size={12} /> {tu('s.6d714e833d')}</button>
        <button type="button" className="btn sm" data-testid="zoom-out" onClick={onZoomOut} title={tu('s.d92a023899')}>−</button>
        <span className="chip-btn" data-testid="zoom-label"><IZoom size={13} /> {Math.round(zoomPct)}%</span>
        <button type="button" className="btn sm" data-testid="zoom-in" onClick={onZoomIn} title={tu('s.45edb67316')}>+</button>
        <button type="button" className="btn sm" data-testid="zoom-fit" onClick={onFit} title={tu('s.c8e02f9957')}>⤢</button>
        <label className="chip-btn" title={tu('s.82ac5f462f')}>
          {tu('s.fd50782b9e')}<select data-testid="snap-select" className="chip-btn" value={snap === 'none' ? 'none' : 'grid'} onChange={(e) => onSnap(e.target.value as SnapMode)}>
            <option value="none">{tu('s.f82a821941')}</option>
            <option value="grid">{tu('s.fd08da7a63')}</option>
          </select>
        </label>
        <label className="chip-btn">
          {tu('s.889e92349e')}<select data-testid="crossfade-select" className="chip-btn" value={String(crossfadeMs)} onChange={(e) => onCrossfade(+e.target.value)}>
            {[0, 20, 40, 80, 120, 250, 500].map((ms) => <option key={ms} value={ms}>{ms} {tu('s.bbb0e8e8cd')}</option>)}
          </select>
        </label>
        <button type="button" className="btn sm" data-testid="undo-btn" onClick={onUndo} disabled={!canUndo} title={canUndo ? tu('t.43bad35d47', { p0: undoLabel }) : tu('s.1b5f34de4c')}>
          <IUndo size={13} /> {tu('s.555ad1c0c3')}</button>
        <button type="button" className="btn sm" data-testid="redo-btn" onClick={onRedo} disabled={!canRedo} title={canRedo ? tu('s.9e506acb19') : tu('s.fc2542322d')}>
          {tu('s.9e506acb19')}</button>
      </div>
      <div className="header-actions" onMouseDown={(e) => e.stopPropagation()}>
        <button type="button" className="btn sm" data-testid="export-btn" onClick={onExport}><IExport size={13} /> {tu('s.80ec6bfa1d')}</button>
        <ThemeToggle />
        <button type="button" className="icon-btn" data-testid="header-settings" onClick={onMixSettings} title={tu('s.d479b2aeb6')}><ISettings /></button>
        <button type="button" className="icon-btn" data-testid="header-more" onClick={onToggleMore} title={tu('s.19f25d5784')} aria-expanded={moreOpen}><IMore /></button>
      </div>
      {moreOpen && (
        <div className="more-menu" data-testid="header-more-menu" onMouseDown={(e) => e.stopPropagation()}>
          {/* review #12: the same menu as on every other screen */}
          <Link to={`/project/${projectId}`} onClick={onToggleMore}>{tu('s.11776859cd')}</Link>
          <Link to={`/project/${projectId}/voices`} onClick={onToggleMore}>{tu('s.a4d5419750')}</Link>
          {appNav().map((it) => <Link key={it.to} to={it.to} onClick={onToggleMore}>{it.label}</Link>)}
          <button type="button" data-testid="header-redo" disabled={!canRedo} title={canRedo ? tu('s.9e506acb19') : tu('s.fc2542322d')} onClick={() => { onRedo(); onToggleMore(); }}>{tu('s.9e506acb19')}</button>
          <button type="button" data-testid="header-relayout" onClick={() => { onRelayout(); onToggleMore(); }}>{tu('s.ece9febbf0')}</button>
        </div>
      )}
    </header>
  );
}
