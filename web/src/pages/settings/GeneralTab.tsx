import { garbleAsrEstimate } from '@/lib/garble-estimate';
import { useEffect, useState } from 'react';
import { useAppState } from '@/store/AppState';
import { getPublicSettings } from '@/api/xai-flow';
import { defaultPathHint, displayWinPath } from '@/lib/win-path';
import { api } from '@/api/client';
import RunpodPanel from './RunpodPanel';
import LocaleSwitcher from '@/i18n/LocaleSwitcher';
import { t as tu } from '@/i18n';

export default function GeneralTab() {
  const { settings, patchSettings, theme, toggleTheme, refreshSettings, status } = useAppState();
  const [dataDir, setDataDir] = useState('');
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void getPublicSettings().then((s) => setDataDir(String(s.data_dir || settings?.data_dir || '')));
  }, [settings?.data_dir]);

  if (!settings) return <div>{tu('common.loading')}</div>;

  async function unload() {
    setBusy(true);
    try {
      const r = await api.unloadGpu();
      if (!r.available) setMsg(tu('s.fdc64e6ca7'));
      else {
        const b = r.before.free_gb ?? (r.before.free_mib != null ? +(r.before.free_mib / 1024).toFixed(2) : null);
        const a = r.after.free_gb ?? (r.after.free_mib != null ? +(r.after.free_mib / 1024).toFixed(2) : null);
        setMsg(b != null && a != null ? tu('t.966f838fdf', { p0: b, p1: a }) : tu('s.46584cffc2'));
      }
      await refreshSettings();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : tu('s.fdc64e6ca7'));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <LocaleSwitcher />
      <div className="panel" style={{ marginBottom: 12 }}>
        <b>{tu('s.cde3676894')}</b>
        <label className="check" style={{ marginTop: 10 }}>
          <input type="checkbox" checked={theme === 'light'} onChange={() => toggleTheme()} />
          {tu('s.1863d645f1')}</label>
      </div>

      <div className="panel" style={{ marginBottom: 12 }}>
        <b>{tu('s.440c53cdd2')}</b>
        <div className="muted">{tu('s.2842d0e7d2')}</div>
        <input className="field" value={displayWinPath(dataDir)} readOnly aria-readonly="true" title={tu('s.b58b682835')} style={{ marginTop: 8, width: '100%' }} data-testid="data-dir" />
      </div>

      <div className="panel" style={{ marginBottom: 12 }}>
        <b>{tu('s.f030e506ef')}</b>
        <select value={settings.qwen_model_size ?? '1.7B'} onChange={(e) => void patchSettings({ qwen_model_size: e.target.value })}>
          <option value="0.6B">0.6B</option>
          <option value="1.7B">1.7B</option>
        </select>
        <div className="muted" style={{ marginTop: 6 }}>{tu('s.32b3efad78')} {status?.backend || tu('s.fdc64e6ca7')}</div>
        <label style={{ display: 'block', marginTop: 10 }}>{tu('s.e27e8412c4')}<select data-testid="tts-backend" value={settings.tts_backend_saved || settings.tts_backend || 'mock'} onChange={(e) => void patchSettings({ tts_backend: e.target.value })} style={{ marginLeft: 8 }}>
            <option value="qwen">qwen (GPU)</option>
            <option value="mock">{tu('s.daa249528d')}</option>
            <option value="runpod_fish">{tu('s.3a9c61eb56')}</option>
          </select>
        </label>
        {settings.tts_backend_source === 'env' && (
          <div className="muted" data-testid="tts-backend-env" style={{ marginTop: 6, color: 'var(--amber)' }}>
            {tu('s.c28b80153a')}{settings.tts_backend}{tu('s.efad5a80e8')}</div>
        )}
        {settings.tts_backend_restart_required && (
          <div data-testid="tts-backend-restart" style={{ marginTop: 6, color: 'var(--amber)' }}>
            {tu('s.d537ccfbab')} {settings.tts_backend_saved}{tu('s.e41234dc36_e412')}</div>
        )}
      </div>

      <RunpodPanel />

      <div className="panel" style={{ marginBottom: 12 }} data-testid="qwen-knobs">
        <b>{tu('s.99def10621')}</b>
        <div className="muted">{tu('s.c4b3f1020a')}</div>
        <label className="check" style={{ marginTop: 8 }}>
          <input type="checkbox" data-testid="qwen-fast-code-predictor" checked={Boolean(settings.qwen_fast_code_predictor)} onChange={(e) => void patchSettings({ qwen_fast_code_predictor: e.target.checked })} />
          {tu('s.4ff52aa0db')}</label>
        <label className="check" style={{ marginTop: 6 }}>
          <input type="checkbox" data-testid="qwen-talker-graph" checked={Boolean(settings.qwen_talker_graph)} disabled={!settings.qwen_fast_code_predictor} title={!settings.qwen_fast_code_predictor ? tu('s.da91658272') : tu('s.a4bc0eeae4')} onChange={(e) => void patchSettings({ qwen_talker_graph: e.target.checked })} />
          {tu('s.ff5e07e3ba')}</label>
        <label className="check" style={{ marginTop: 6 }}>
          <input type="checkbox" data-testid="qwen-stress-lora-enabled" checked={settings.qwen_stress_lora_enabled !== false} onChange={(e) => void patchSettings({ qwen_stress_lora_enabled: e.target.checked })} />
          {tu('s.8e5da777a2')}</label>
        <label className="check" style={{ marginTop: 6 }}>
          <input type="checkbox" data-testid="qwen-deterministic" checked={Boolean(settings.qwen_deterministic)} onChange={(e) => void patchSettings({ qwen_deterministic: e.target.checked })} />
          {tu('s.fa4c594167')}</label>
        <label className="check" style={{ marginTop: 6 }}>
          <input type="checkbox" data-testid="qwen-warmup-on-start" checked={!!settings.qwen_warmup_on_start} onChange={(e) => void patchSettings({ qwen_warmup_on_start: e.target.checked })} />
          {tu('s.8147adf027')}</label>
        <label className="check" style={{ marginTop: 6 }}>
          <input type="checkbox" data-testid="tts-validate-enabled" checked={settings.tts_validate_enabled !== false} onChange={(e) => void patchSettings({ tts_validate_enabled: e.target.checked })} />
          {tu('s.2e8ad848ec')}</label>
        <label style={{ display: 'block', marginTop: 6 }}>{tu('s.b745765d5a')}<input className="field" type="number" min={0} max={5} data-testid="tts-retry-attempts" value={settings.tts_retry_attempts ?? 2} onChange={(e) => void patchSettings({ tts_retry_attempts: Math.max(0, Math.min(5, Number(e.target.value) || 0)) })} style={{ width: 80, marginLeft: 8 }} />
        </label>
        <label className="check" style={{ marginTop: 6 }}>
          <input type="checkbox" data-testid="tts-short-line-check" checked={settings.tts_short_line_check !== false} onChange={(e) => void patchSettings({ tts_short_line_check: e.target.checked })} />
          {tu('s.c3ef4f3a19')}</label>
        <label className="check" style={{ marginTop: 6 }}>
          <input type="checkbox" data-testid="tts-short-line-context" checked={!!settings.tts_short_line_context} onChange={(e) => void patchSettings({ tts_short_line_context: e.target.checked })} />
          {tu('s.38e410b23f')}</label>
      </div>

      <div className="panel" style={{ marginBottom: 12 }} data-testid="garble-panel">
        <b>{tu('s.86f792beba')}</b>
        <label className="check" style={{ marginTop: 8 }}>
          <input type="checkbox" data-testid="garble-enabled" checked={Boolean(settings.tts_garble_check_enabled)} onChange={(e) => void patchSettings({ tts_garble_check_enabled: e.target.checked })} />
          {tu('s.0bbc030188')}</label>
        <div className="muted" style={{ fontSize: 12, marginTop: 4 }} data-testid="garble-recheck-hint">{tu('s.65355ec88f')}</div>
        {settings.tts_garble_check_enabled && (
          <>
            <div className={settings.tts_garble_asr_model ? 'warn' : 'err'} data-testid="garble-asr-estimate" style={{ marginTop: 6 }}>
              {settings.tts_garble_asr_model
                ? tu('t.270a80da7e', { p0: garbleAsrEstimate(71, settings.tts_garble_asr_device || 'cpu') })
                : tu('s.6ee84dc922')}
            </div>
            <label style={{ display: 'block', marginTop: 6 }}>{tu('s.6c26d17796')}<input className="field" data-testid="garble-asr-model" defaultValue={settings.tts_garble_asr_model ?? ''} placeholder="medium" onBlur={(e) => void patchSettings({ tts_garble_asr_model: e.target.value.trim() })} style={{ width: 160, marginLeft: 8 }} />
            </label>
            <label style={{ display: 'block', marginTop: 6 }}>{tu('s.27aa1382c4')}<input className="field" data-testid="garble-asr-python" defaultValue={settings.tts_garble_asr_python ?? ''} placeholder={String.raw`C:\pys\Python310\python.exe`} onBlur={(e) => void patchSettings({ tts_garble_asr_python: e.target.value.trim() })} style={{ width: '100%' }} />
            </label>
            <label style={{ display: 'block', marginTop: 6 }}>{tu('s.bc791dbe7e')}<select className="field" data-testid="garble-asr-device" value={settings.tts_garble_asr_device || 'cpu'} onChange={(e) => void patchSettings({ tts_garble_asr_device: e.target.value })} style={{ marginLeft: 8 }}>
                <option value="cpu">cpu</option>
                <option value="cuda">cuda</option>
              </select>
            </label>
          </>
        )}
      </div>

      <div className="panel" style={{ marginBottom: 12 }}>
        <b>{tu('s.970f5f77c0')}</b>
        <label style={{ display: 'block', marginTop: 10 }}>{tu('s.f1f1eed62c')}<input className="field" defaultValue={settings.xai_model ?? 'grok-4.3-latest'} onBlur={(e) => void patchSettings({ xai_model: e.target.value })} style={{ width: '100%' }} />
        </label>
        <label style={{ display: 'block', marginTop: 10 }}>reasoning_effort
          <select value={settings.xai_reasoning_effort ?? 'low'} onChange={(e) => void patchSettings({ xai_reasoning_effort: e.target.value as 'none' | 'low' | 'medium' | 'high' })}>
            <option value="none">none</option>
            <option value="low">{tu('s.dd8598e140')}</option>
            <option value="medium">medium</option>
            <option value="high">high</option>
          </select>
        </label>
      </div>

      <div className="panel" style={{ marginBottom: 12, display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
        <div>
          <b>{tu('s.e8bdcadcca')}</b>
          <div className="muted">{tu('s.f963fb3419')}</div>
          {msg && <div style={{ marginTop: 6 }}>{msg}</div>}
        </div>
        <button className="btn primary sm" type="button" disabled={busy} onClick={() => void unload()}>
          {busy ? tu('s.8734ff3fdd') : tu('s.0b76f655e6')}
        </button>
      </div>

      <div className="panel" style={{ marginBottom: 12 }}>
        <b>{tu('s.fd4fdd45eb')}</b>
        <div className="muted">{tu('s.2112e48c85')}</div>
        <PathField label="CustomVoice 1.7B" value={settings.qwen_customvoice_path ?? ''} hint={defaultPathHint(String.raw`D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-CustomVoice`)} onSave={(v) => void patchSettings({ qwen_customvoice_path: v })} />
        <PathField label={tu('s.4c653aabcc')} value={settings.qwen_base_path ?? ''} hint={defaultPathHint(String.raw`D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-Base`)} onSave={(v) => void patchSettings({ qwen_base_path: v })} />
        <PathField label="VoiceDesign 1.7B" value={settings.qwen_voicedesign_path ?? ''} hint={defaultPathHint(String.raw`D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-VoiceDesign`)} onSave={(v) => void patchSettings({ qwen_voicedesign_path: v })} />
        <PathField label="Stress LoRA (1.7B)" value={settings.qwen_stress_lora_path ?? ''} hint={tu('s.217fb208e8')} onSave={(v) => void patchSettings({ qwen_stress_lora_path: v })} />
        <PathField label="RUAccent turbo3.1 workdir" value={settings.ruaccent_workdir ?? ''} hint={defaultPathHint(String.raw`D:\models\ruaccent`)} onSave={(v) => void patchSettings({ ruaccent_workdir: v })} />
      </div>
    </div>
  );
}

function PathField({ label, value, hint, onSave }: { label: string; value: string; hint?: string; onSave: (v: string) => void }) {
  const shown = displayWinPath(value);
  const [v, setV] = useState(shown);
  useEffect(() => { setV(displayWinPath(value)); }, [value]);
  return (
    <label style={{ display: 'block', marginTop: 8 }}>
      {label}
      <input className="field" value={v} onChange={(e) => setV(e.target.value)} onBlur={() => { const next = displayWinPath(v); setV(next); if (next !== shown) onSave(next); }} style={{ width: '100%' }} />
      {hint && <div className="muted">{hint}</div>}
    </label>
  );
}

