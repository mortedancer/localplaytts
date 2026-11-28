import { fadePath } from '@/lib/eq-curve';
import { t as tu } from '@/i18n';

export default function FadeControl({
  fadeIn, fadeOut, onChange,
}: {
  fadeIn: number; fadeOut: number;
  onChange: (which: 'fade_in_ms' | 'fade_out_ms', value: number) => void;
}) {
  return (
    <div>
      <div className="muted" style={{ marginTop: 10 }}>{tu('s.e30bf3ec6b')}</div>
      <div className="fade-block">
        <div className="fade-g">
          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11 }}>
            <span className="muted">Fade In</span><b data-testid="fade-in-val">{fadeIn} {tu('s.bbb0e8e8cd')}</b>
          </div>
          <svg viewBox="0 0 120 48" aria-hidden>
            <path d={fadePath('in', 120, 48)} fill="rgba(167,139,250,0.25)" stroke="#a78bfa" />
          </svg>
          <input data-testid="fade-in" className="tl-range" type="range" min={0} max={2000} step={10} value={fadeIn} onChange={(e) => onChange('fade_in_ms', +e.target.value)} />
        </div>
        <div className="fade-g">
          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11 }}>
            <span className="muted">Fade Out</span><b data-testid="fade-out-val">{fadeOut} {tu('s.bbb0e8e8cd')}</b>
          </div>
          <svg viewBox="0 0 120 48" aria-hidden>
            <path d={fadePath('out', 120, 48)} fill="rgba(167,139,250,0.25)" stroke="#a78bfa" />
          </svg>
          <input data-testid="fade-out" className="tl-range" type="range" min={0} max={2000} step={10} value={fadeOut} onChange={(e) => onChange('fade_out_ms', +e.target.value)} />
        </div>
      </div>
    </div>
  );
}
