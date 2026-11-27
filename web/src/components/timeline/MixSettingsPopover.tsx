import type { Mix } from '@/types/models';

export default function MixSettingsPopover({
  mix, follow, onFollow, onMix, onClose,
}: {
  mix: Mix;
  follow: boolean;
  onFollow: (v: boolean) => void;
  onMix: (patch: Partial<Mix>) => void;
  onClose: () => void;
}) {
  return (
    <div className="mix-pop" data-testid="mix-settings" role="dialog" aria-label="Настройки микса">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h4>Настройки микса</h4>
        <button type="button" className="icon-btn" data-testid="mix-settings-close" onClick={onClose} title="Закрыть">✕</button>
      </div>
      <label>LUFS
        <input data-testid="mix-lufs" type="number" value={mix.normalize_lufs ?? -16} onChange={(e) => onMix({ normalize_lufs: +e.target.value })} />
      </label>
      <label>Частота
        <input data-testid="mix-rate" type="number" value={mix.sample_rate} onChange={(e) => onMix({ sample_rate: +e.target.value })} />
      </label>
      <label>Формат
        <select data-testid="mix-format" value={mix.format ?? 'wav'} onChange={(e) => onMix({ format: e.target.value as Mix['format'] })}>
          <option value="wav">wav</option>
          <option value="flac">flac</option>
          <option value="mp3">mp3</option>
        </select>
      </label>
      <label>Ducking
        <input data-testid="mix-ducking" type="checkbox" checked={Boolean(mix.ducking)} onChange={(e) => onMix({ ducking: e.target.checked })} />
      </label>
      <label>Ducking, дБ
        <input data-testid="mix-ducking-db" type="number" value={mix.ducking_db ?? -9} onChange={(e) => onMix({ ducking_db: +e.target.value })} disabled={!mix.ducking} title={!mix.ducking ? 'Включите Ducking, чтобы задать уровень' : undefined} />
      </label>
      <label>Следовать за плейхедом
        <input data-testid="follow-playhead" type="checkbox" checked={follow} onChange={(e) => onFollow(e.target.checked)} />
      </label>
    </div>
  );
}
