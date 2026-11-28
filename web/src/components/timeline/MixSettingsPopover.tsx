import type { Mix } from '@/types/models';
import { t as tu } from '@/i18n';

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
    <div className="mix-pop" data-testid="mix-settings" role="dialog" aria-label={tu('s.d479b2aeb6')}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h4>{tu('s.d479b2aeb6')}</h4>
        <button type="button" className="icon-btn" data-testid="mix-settings-close" onClick={onClose} title={tu('s.4ae50d3073')}>✕</button>
      </div>
      <label>LUFS
        <input data-testid="mix-lufs" type="number" value={mix.normalize_lufs ?? -16} onChange={(e) => onMix({ normalize_lufs: +e.target.value })} />
      </label>
      <label>{tu('s.07c6cf74f2')}<input data-testid="mix-rate" type="number" value={mix.sample_rate} onChange={(e) => onMix({ sample_rate: +e.target.value })} />
      </label>
      <label>{tu('s.b9563c38ab')}<select data-testid="mix-format" value={mix.format ?? 'wav'} onChange={(e) => onMix({ format: e.target.value as Mix['format'] })}>
          <option value="wav">wav</option>
          <option value="flac">flac</option>
          <option value="mp3">mp3</option>
        </select>
      </label>
      <label>Ducking
        <input data-testid="mix-ducking" type="checkbox" checked={Boolean(mix.ducking)} onChange={(e) => onMix({ ducking: e.target.checked })} />
      </label>
      <label>{tu('s.f75fbd4b26')}<input data-testid="mix-ducking-db" type="number" value={mix.ducking_db ?? -9} onChange={(e) => onMix({ ducking_db: +e.target.value })} disabled={!mix.ducking} title={!mix.ducking ? tu('s.bb8db7ce25') : undefined} />
      </label>
      <label>{tu('s.e3a2d64bdb')}<input data-testid="follow-playhead" type="checkbox" checked={follow} onChange={(e) => onFollow(e.target.checked)} />
      </label>
    </div>
  );
}
