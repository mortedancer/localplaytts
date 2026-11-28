import { Link } from 'react-router-dom';
import { LogoMark, IPlay, IPause, IStop, IZoom, IUndo, IExport, ISettings, IMore } from '@/components/Icons';
import { APP_NAV, ThemeToggle } from '@/components/Chrome';
import type { SnapMode } from '@/store/mixer';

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
          <div className="sub">синтез речи и многодорожечный микшер</div>
        </div>
      </Link>
      <div className="transport" onMouseDown={(e) => e.stopPropagation()}>
        {/* pc-run-fixes-6 (review #12): an explicit way back to the lines of this play */}
        <Link to={`/project/${projectId}`} className="btn sm ghost" data-testid="timeline-back-project">← К репликам</Link>
        <button type="button" className="btn sm" data-testid="transport-play" onClick={onPlay}>
          {playing ? <><IPause size={12} /> Пауза</> : <><IPlay size={12} /> Воспроизвести</>}
        </button>
        <button type="button" className="btn sm" data-testid="transport-stop" onClick={onStop} disabled={atStart && !playing} title={atStart && !playing ? 'Уже в начале' : 'Стоп и в начало'}>
          <IStop size={12} /> Стоп
        </button>
        <button type="button" className="btn sm" data-testid="zoom-out" onClick={onZoomOut} title="Уменьшить">−</button>
        <span className="chip-btn" data-testid="zoom-label"><IZoom size={13} /> {Math.round(zoomPct)}%</span>
        <button type="button" className="btn sm" data-testid="zoom-in" onClick={onZoomIn} title="Увеличить">+</button>
        <button type="button" className="btn sm" data-testid="zoom-fit" onClick={onFit} title="Вписать проект">⤢</button>
        <label className="chip-btn" title="Привязка к краям клипов (включая другие дорожки), плейхеду, нулю и сетке. Alt временно отключает.">
          Привязка:
          <select data-testid="snap-select" className="chip-btn" value={snap === 'none' ? 'none' : 'grid'} onChange={(e) => onSnap(e.target.value as SnapMode)}>
            <option value="none">Нет</option>
            <option value="grid">Все</option>
          </select>
        </label>
        <label className="chip-btn">
          Кроссфейд:
          <select data-testid="crossfade-select" className="chip-btn" value={String(crossfadeMs)} onChange={(e) => onCrossfade(+e.target.value)}>
            {[0, 20, 40, 80, 120, 250, 500].map((ms) => <option key={ms} value={ms}>{ms} мс</option>)}
          </select>
        </label>
        <button type="button" className="btn sm" data-testid="undo-btn" onClick={onUndo} disabled={!canUndo} title={canUndo ? `Отменить: ${undoLabel}` : 'Нечего отменять'}>
          <IUndo size={13} /> Отменить
        </button>
        <button type="button" className="btn sm" data-testid="redo-btn" onClick={onRedo} disabled={!canRedo} title={canRedo ? 'Повторить' : 'Нечего повторять'}>
          Повторить
        </button>
      </div>
      <div className="header-actions" onMouseDown={(e) => e.stopPropagation()}>
        <button type="button" className="btn sm" data-testid="export-btn" onClick={onExport}><IExport size={13} /> Экспорт микса</button>
        <ThemeToggle />
        <button type="button" className="icon-btn" data-testid="header-settings" onClick={onMixSettings} title="Настройки микса"><ISettings /></button>
        <button type="button" className="icon-btn" data-testid="header-more" onClick={onToggleMore} title="Ещё" aria-expanded={moreOpen}><IMore /></button>
      </div>
      {moreOpen && (
        <div className="more-menu" data-testid="header-more-menu" onMouseDown={(e) => e.stopPropagation()}>
          {/* review #12: the same menu as on every other screen */}
          <Link to={`/project/${projectId}`} onClick={onToggleMore}>Реплики</Link>
          <Link to={`/project/${projectId}/voices`} onClick={onToggleMore}>Голоса для сцены</Link>
          {APP_NAV.map((it) => <Link key={it.to} to={it.to} onClick={onToggleMore}>{it.label}</Link>)}
          <button type="button" data-testid="header-redo" disabled={!canRedo} title={canRedo ? 'Повторить' : 'Нечего повторять'} onClick={() => { onRedo(); onToggleMore(); }}>Повторить</button>
          <button type="button" data-testid="header-relayout" onClick={() => { onRelayout(); onToggleMore(); }}>Разложить по порядку реплик</button>
        </div>
      )}
    </header>
  );
}
