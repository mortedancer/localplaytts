import { eqCurvePoints } from '@/lib/eq-curve';
import { t as tu } from '@/i18n';

export default function EqControl({
  low, mid, high, onChange,
}: {
  low: number; mid: number; high: number;
  onChange: (band: 'eq_low' | 'eq_mid' | 'eq_high', value: number) => void;
}) {
  const pts = eqCurvePoints(low, mid, high, 80);
  const w = 200, h = 80, midY = 40, pxPerDb = 3;
  const d = pts.map((p, i) => {
    const x = (i / (pts.length - 1)) * w;
    const y = midY - p.db * pxPerDb;
    return `${i === 0 ? 'M' : 'L'} ${x.toFixed(2)} ${y.toFixed(2)}`;
  }).join(' ');
  return (
    <div className="eq-block">
      <div className="muted">{tu('s.337a381142')}</div>
      <svg className="eq" viewBox={`0 0 ${w} ${h}`} width="100%" data-testid="eq-curve" aria-hidden>
        {[20, 100, 1000, 10000, 20000].map((f) => {
          const x = ((Math.log10(f) - Math.log10(20)) / (Math.log10(20000) - Math.log10(20))) * w;
          return <line key={f} x1={x} x2={x} y1={0} y2={h} stroke="#1c2229" />;
        })}
        <line x1={0} x2={w} y1={midY} y2={midY} stroke="#2a3038" />
        <path d={d} fill="none" stroke="#a78bfa" strokeWidth="2" />
      </svg>
      <div className="eq-knobs">
        <label>{tu('s.7f523ba971')} {low >= 0 ? '+' : ''}{low.toFixed(1)} {tu('s.ee7194d258')}<input data-testid="eq-low" className="tl-range" type="range" min={-12} max={12} step={0.5} value={low} onChange={(e) => onChange('eq_low', +e.target.value)} />
        </label>
        <label>{tu('s.c9b5eb57ac')} {mid >= 0 ? '+' : ''}{mid.toFixed(1)} {tu('s.ee7194d258')}<input data-testid="eq-mid" className="tl-range" type="range" min={-12} max={12} step={0.5} value={mid} onChange={(e) => onChange('eq_mid', +e.target.value)} />
        </label>
        <label>{tu('s.0b4fa1a0d5')} {high >= 0 ? '+' : ''}{high.toFixed(1)} {tu('s.ee7194d258')}<input data-testid="eq-high" className="tl-range" type="range" min={-12} max={12} step={0.5} value={high} onChange={(e) => onChange('eq_high', +e.target.value)} />
        </label>
      </div>
    </div>
  );
}
