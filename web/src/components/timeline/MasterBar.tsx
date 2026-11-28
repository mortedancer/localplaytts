import { ICrown, IPlay, IPause, ISettings } from '@/components/Icons';
import { formatClock, linearToDb } from '@/lib/format';
import { t as tu } from '@/i18n';

export default function MasterBar({
  playing, position, duration, master, peakL, peakR, holdL, holdR, onPlay, onMaster, onMixSettings,
}: {
  playing: boolean;
  position: number;
  duration: number;
  master: number;
  peakL: number;
  peakR: number;
  holdL: number;
  holdR: number;
  onPlay: () => void;
  onMaster: (linear: number) => void;
  onMixSettings: () => void;
}) {
  const db = linearToDb(master ?? 1);
  return (
    <footer className="mixer-foot">
      <button type="button" className="btn primary sm" data-testid="master-play" onClick={onPlay}>
        {playing ? <IPause size={12} /> : <IPlay size={12} />}
      </button>
      <div className="clock">
        <div className="muted">{tu('s.c139a7f870')}</div>
        <b data-testid="mix-playhead">{formatClock(position, 3)}</b>
      </div>
      <div className="clock">
        <div className="muted">{tu('s.d4168ace06')}</div>
        <b data-testid="mix-duration">{formatClock(duration, 3)}</b>
      </div>
      <div className="master">
        <ICrown size={14} /> {tu('s.dd16b9fb45')}<b>{db.toFixed(1)} {tu('s.ee7194d258')}</b>
        <input data-testid="master-volume" className="tl-range" type="range" min={-24} max={6} step={0.5} value={Math.max(-24, Math.min(6, db))} onChange={(e) => onMaster(Math.pow(10, +e.target.value / 20))} />
      </div>
      <div className="meters" data-testid="meters">
        <MeterRow label="L" peak={peakL} hold={holdL} testId="meter-l" />
        <MeterRow label="R" peak={peakR} hold={holdR} testId="meter-r" />
      </div>
      <button type="button" className="icon-btn" data-testid="footer-settings" onClick={onMixSettings} title={tu('s.d479b2aeb6')}><ISettings /></button>
    </footer>
  );
}

function MeterRow({ label, peak, hold, testId }: { label: string; peak: number; hold: number; testId: string }) {
  const toPct = (db: number) => {
    if (!Number.isFinite(db)) return 0;
    return Math.max(0, Math.min(100, ((db + 60) / 60) * 100));
  };
  return (
    <div className="meter-row" data-testid={testId} data-db={Number.isFinite(peak) ? peak.toFixed(1) : '-inf'}>
      <span>{label}</span>
      <div className="meter-track">
        <i className="meter-fill" style={{ width: `${toPct(peak)}%` }} />
        <i className="meter-hold" style={{ left: `${toPct(hold)}%` }} />
      </div>
      <span>{Number.isFinite(hold) ? hold.toFixed(1) : '−∞'}</span>
    </div>
  );
}
