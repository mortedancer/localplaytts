/** D3: export tempo for a level; «наследовать» = take it from the scene / project. */
import { TEMPO_CHOICES, tempoLabel } from '@/api/tempo';

export default function TempoSelect({ value, inherited, inheritLabel, onChange, testId, label, disabled }: {
  value: number | null | undefined; inherited?: number; inheritLabel?: string; label?: string;
  onChange: (t: number | null) => void; testId: string; disabled?: boolean;
}) {
  const choices = value != null && !TEMPO_CHOICES.includes(value) ? [...TEMPO_CHOICES, value].sort((a, b) => a - b) : TEMPO_CHOICES;
  return (
    <label className="tempo-select" title="Темп экспорта: микс, WAV/MP3/ZIP и таймкоды; высота голоса не меняется">
      {label && <span className="muted">{label}</span>}
      <select className="field" value={value == null ? '' : String(value)} disabled={disabled}
        onChange={(e) => onChange(e.target.value === '' ? null : Number(e.target.value))} data-testid={testId}>
        {inheritLabel !== undefined && <option value="">{inheritLabel}{inherited != null ? ` (${tempoLabel(inherited)})` : ''}</option>}
        {choices.map((t) => <option key={t} value={String(t)}>{tempoLabel(t)}</option>)}
      </select>
    </label>
  );
}
