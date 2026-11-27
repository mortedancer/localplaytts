import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAppState } from '@/store/AppState';
import { getCapabilities, getSystemStatus } from '@/api/xai-flow';

interface ModuleRow {
  id: string;
  title: string;
  status: string;
  detail: string;
  ok: boolean | null;
}

export default function ModulesTab() {
  const { settings, patchSettings } = useAppState();
  const [rows, setRows] = useState<ModuleRow[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const [caps, status] = await Promise.all([getCapabilities(), getSystemStatus()]);
        const ru = (caps.ruaccent || {}) as Record<string, unknown>;
        const ff = (caps.ffmpeg || {}) as Record<string, unknown>;
        const list: ModuleRow[] = [
          {
            id: 'xai',
            title: 'xAI авторазметка',
            status: settings?.module_enabled ? (settings.key_configured ? 'включён' : 'включён, ключ не сохранён') : 'выключен',
            detail: `Модель ${settings?.xai_model || 'grok-4.3-latest'}. Ключ ${settings?.key_configured ? 'сохранён (не проверен живым запросом)' : 'не задан'}.`,
            ok: Boolean(settings?.module_enabled && settings.key_configured),
          },
          {
            id: 'ruaccent',
            title: 'RUAccent',
            status: ru.available ? 'доступен' : settings?.ruaccent_enabled ? 'включён, но не загружен' : 'выключен',
            detail: String(ru.label || ru.message || ru.detail || (ru.available ? 'локальная разметка ударений' : 'нет данных')),
            ok: ru.available == null ? null : Boolean(ru.available),
          },
          {
            id: 'ffmpeg',
            title: 'ffmpeg',
            status: ff.available ? 'найден' : 'не найден',
            detail: ff.available ? String(ff.path || 'ffmpeg в PATH') : 'Нужен для экспорта микса и loudnorm. Для локального WAV не обязателен.',
            ok: ff.available == null ? null : Boolean(ff.available),
          },
        ];
        if (!cancelled) {
          void status;
          setRows(list);
        }
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : 'Не удалось получить статус модулей');
      }
    }
    void load();
    return () => { cancelled = true; };
  }, [settings]);

  if (!settings) return <div>Загрузка…</div>;

  return (
    <div>
      {error && <div className="err">{error}</div>}
      {rows.map((row) => (
        <div className="panel" key={row.id} style={{ marginBottom: 12 }} data-testid={`module-${row.id}`}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <b>{row.title}</b>
              <div className={row.ok ? 'ok' : row.ok === false ? 'warn' : 'muted'}>{row.status}</div>
              <div className="muted">{row.detail}</div>
            </div>
            {row.id === 'xai' && (
              <label className="switch">
                <input type="checkbox" checked={settings.module_enabled} onChange={(e) => void patchSettings({ module_enabled: e.target.checked })} />
                <span />
              </label>
            )}
            {row.id === 'ruaccent' && (
              <label className="switch">
                <input type="checkbox" checked={Boolean(settings.ruaccent_enabled)} onChange={(e) => void patchSettings({ ruaccent_enabled: e.target.checked })} />
                <span />
              </label>
            )}
          </div>
        </div>
      ))}
      <div className="panel">
        <b>Голоса</b>
        <p className="muted">Библиотека голосов и клонирование — отдельный раздел.</p>
        <Link to="/voices" className="btn sm">Открыть библиотеку голосов</Link>
      </div>
    </div>
  );
}
