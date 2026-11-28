/** D3: ×1 / ×1,25 / ×1,5 / ×2 listening speed (pitch kept). */
import { PLAYBACK_RATES, rateLabel, setPlaybackRate, usePlaybackRate } from '@/lib/playback-rate';
import { t as tu } from '@/i18n';

export default function PlaybackRateControl({ testId = 'rate', compact = false }: { testId?: string; compact?: boolean }) {
  const rate = usePlaybackRate();
  return (
    <div className="rate-ctl" role="radiogroup" aria-label={tu('s.9c417fd0ed')} data-testid={testId} data-rate={rate}
      title={tu('s.ef70ae78d5')}>
      {!compact && <span className="muted">{tu('s.09625bf08f')}</span>}
      {PLAYBACK_RATES.map((r) => (
        <button key={r} type="button" role="radio" aria-checked={rate === r} className={rate === r ? 'on' : ''}
          onClick={() => setPlaybackRate(r)} data-testid={`${testId}-${r}`}>{rateLabel(r)}</button>
      ))}
    </div>
  );
}
