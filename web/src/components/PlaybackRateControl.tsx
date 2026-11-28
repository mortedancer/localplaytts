/** D3: ×1 / ×1,25 / ×1,5 / ×2 listening speed (pitch kept). */
import { PLAYBACK_RATES, rateLabel, setPlaybackRate, usePlaybackRate } from '@/lib/playback-rate';

export default function PlaybackRateControl({ testId = 'rate', compact = false }: { testId?: string; compact?: boolean }) {
  const rate = usePlaybackRate();
  return (
    <div className="rate-ctl" role="radiogroup" aria-label="Скорость прослушивания" data-testid={testId} data-rate={rate}
      title="Скорость прослушивания — высота голоса не меняется. Темп экспорта задаётся отдельно.">
      {!compact && <span className="muted">Скорость</span>}
      {PLAYBACK_RATES.map((r) => (
        <button key={r} type="button" role="radio" aria-checked={rate === r} className={rate === r ? 'on' : ''}
          onClick={() => setPlaybackRate(r)} data-testid={`${testId}-${r}`}>{rateLabel(r)}</button>
      ))}
    </div>
  );
}
