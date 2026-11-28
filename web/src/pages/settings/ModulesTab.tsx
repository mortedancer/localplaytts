import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAppState } from '@/store/AppState';
import { getCapabilities, getSystemStatus } from '@/api/xai-flow';
import { t as tu } from '@/i18n';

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
            title: tu('s.ad986f032f'),
            status: settings?.module_enabled ? (settings.key_configured ? tu('s.bbbf38509d') : tu('s.9dd3f2738b')) : tu('s.0b48cc8756'),
            detail: tu('t.dcf04d4bc5', { p0: settings?.xai_model || 'grok-4.3-latest', p1: settings?.key_configured ? tu('s.788c38ae2b') : tu('s.55331e77f7') }),
            ok: Boolean(settings?.module_enabled && settings.key_configured),
          },
          {
            id: 'ruaccent',
            title: 'RUAccent',
            status: ru.available ? tu('s.990c7155f2') : settings?.ruaccent_enabled ? tu('s.414f0d7fd1') : tu('s.0b48cc8756'),
            detail: String(ru.label || ru.message || ru.detail || (ru.available ? tu('s.186c7e445d') : tu('s.fdc64e6ca7'))),
            ok: ru.available == null ? null : Boolean(ru.available),
          },
          {
            id: 'ffmpeg',
            title: 'ffmpeg',
            status: ff.available ? tu('s.669801e882') : tu('s.020940e35b'),
            detail: ff.available ? String(ff.path || tu('s.ba8c31753f')) : tu('s.fb1d141bbe'),
            ok: ff.available == null ? null : Boolean(ff.available),
          },
        ];
        if (!cancelled) {
          void status;
          setRows(list);
        }
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : tu('s.6bf531944d'));
      }
    }
    void load();
    return () => { cancelled = true; };
  }, [settings]);

  if (!settings) return <div>{tu('common.loading')}</div>;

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
        <b>{tu('s.d7b43210e5')}</b>
        <p className="muted">{tu('s.72c6d19244')}</p>
        <Link to="/voices" className="btn sm">{tu('s.dbff7e5184')}</Link>
      </div>
    </div>
  );
}
