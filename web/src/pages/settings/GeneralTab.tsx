import { garbleAsrEstimate } from '@/lib/garble-estimate';
import { useEffect, useState } from 'react';
import { useAppState } from '@/store/AppState';
import { getPublicSettings } from '@/api/xai-flow';
import { defaultPathHint, displayWinPath } from '@/lib/win-path';
import { api } from '@/api/client';
import RunpodPanel from './RunpodPanel';

export default function GeneralTab() {
  const { settings, patchSettings, theme, toggleTheme, refreshSettings, status } = useAppState();
  const [dataDir, setDataDir] = useState('');
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void getPublicSettings().then((s) => setDataDir(String(s.data_dir || settings?.data_dir || '')));
  }, [settings?.data_dir]);

  if (!settings) return <div>Загрузка…</div>;

  async function unload() {
    setBusy(true);
    try {
      const r = await api.unloadGpu();
      if (!r.available) setMsg('нет данных');
      else {
        const b = r.before.free_gb ?? (r.before.free_mib != null ? +(r.before.free_mib / 1024).toFixed(2) : null);
        const a = r.after.free_gb ?? (r.after.free_mib != null ? +(r.after.free_mib / 1024).toFixed(2) : null);
        setMsg(b != null && a != null ? `Свободно до: ${b} ГБ · после: ${a} ГБ` : 'Память GPU освобождена');
      }
      await refreshSettings();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'нет данных');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <div className="panel" style={{ marginBottom: 12 }}>
        <b>Тема оформления</b>
        <label className="check" style={{ marginTop: 10 }}>
          <input type="checkbox" checked={theme === 'light'} onChange={() => toggleTheme()} />
          Светлая тема (по умолчанию тёмная, как на эскизах)
        </label>
      </div>

      <div className="panel" style={{ marginBottom: 12 }}>
        <b>Папка данных</b>
        <div className="muted">Каталог проектов и настроек на этом компьютере. Поле только для чтения.</div>
        <input className="field" value={displayWinPath(dataDir)} readOnly aria-readonly="true" title="Папка данных задаётся при запуске (--data-dir); здесь только показ" style={{ marginTop: 8, width: '100%' }} data-testid="data-dir" />
      </div>

      <div className="panel" style={{ marginBottom: 12 }}>
        <b>Размер модели Qwen</b>
        <select value={settings.qwen_model_size ?? '1.7B'} onChange={(e) => void patchSettings({ qwen_model_size: e.target.value })}>
          <option value="0.6B">0.6B</option>
          <option value="1.7B">1.7B</option>
        </select>
        <div className="muted" style={{ marginTop: 6 }}>Текущий бэкенд: {status?.backend || 'нет данных'}</div>
        <label style={{ display: 'block', marginTop: 10 }}>TTS-бэкенд при запуске API
          <select data-testid="tts-backend" value={settings.tts_backend_saved || settings.tts_backend || 'mock'} onChange={(e) => void patchSettings({ tts_backend: e.target.value })} style={{ marginLeft: 8 }}>
            <option value="qwen">qwen (GPU)</option>
            <option value="mock">mock (без GPU, тестовый)</option>
            <option value="runpod_fish">runpod_fish (Fish Audio Drama 3 в облаке Runpod, платно)</option>
          </select>
        </label>
        {settings.tts_backend_source === 'env' && (
          <div className="muted" data-testid="tts-backend-env" style={{ marginTop: 6, color: 'var(--amber)' }}>
            Сейчас бэкенд задан переменной окружения LOCALPLAYTTS_TTS_BACKEND ({settings.tts_backend}) — она важнее этой настройки.
          </div>
        )}
        {settings.tts_backend_restart_required && (
          <div data-testid="tts-backend-restart" style={{ marginTop: 6, color: 'var(--amber)' }}>
            Сохранено: {settings.tts_backend_saved}. Применится после перезапуска API: .\scripts\manage.ps1 restart api
          </div>
        )}
      </div>

      <RunpodPanel />

      <div className="panel" style={{ marginBottom: 12 }} data-testid="qwen-knobs">
        <b>Синтез Qwen: качество и ускорения</b>
        <div className="muted">Ускорения и LoRA применяются при следующей загрузке модели (она перезагрузится сама). Если реплики выходят «кашей», выключите ускорения.</div>
        <label className="check" style={{ marginTop: 8 }}>
          <input type="checkbox" data-testid="qwen-fast-code-predictor" checked={Boolean(settings.qwen_fast_code_predictor)} onChange={(e) => void patchSettings({ qwen_fast_code_predictor: e.target.checked })} />
          Быстрый code predictor (CUDA graphs) — быстрее, по умолчанию выкл.
        </label>
        <label className="check" style={{ marginTop: 6 }}>
          <input type="checkbox" data-testid="qwen-talker-graph" checked={Boolean(settings.qwen_talker_graph)} disabled={!settings.qwen_fast_code_predictor} title={!settings.qwen_fast_code_predictor ? 'Сначала включите быстрый code predictor' : 'CUDA graph для talker'} onChange={(e) => void patchSettings({ qwen_talker_graph: e.target.checked })} />
          CUDA graph для talker (только вместе с быстрым code predictor)
        </label>
        <label className="check" style={{ marginTop: 6 }}>
          <input type="checkbox" data-testid="qwen-stress-lora-enabled" checked={settings.qwen_stress_lora_enabled !== false} onChange={(e) => void patchSettings({ qwen_stress_lora_enabled: e.target.checked })} />
          Stress LoRA для клона 1.7B (ударения)
        </label>
        <label className="check" style={{ marginTop: 6 }}>
          <input type="checkbox" data-testid="qwen-deterministic" checked={Boolean(settings.qwen_deterministic)} onChange={(e) => void patchSettings({ qwen_deterministic: e.target.checked })} />
          Детерминированный режим torch (по умолчанию выкл.; на torch 2.11 ломает клон — тогда реплика повторяется без него). Применяется сразу, без перезапуска API
        </label>
        <label className="check" style={{ marginTop: 6 }}>
          <input type="checkbox" data-testid="qwen-warmup-on-start" checked={!!settings.qwen_warmup_on_start} onChange={(e) => void patchSettings({ qwen_warmup_on_start: e.target.checked })} />
          Прогревать Qwen при запуске API (сразу занимает видеопамять; по умолчанию выкл. — модель загрузится при первой реплике Qwen)
        </label>
        <label className="check" style={{ marginTop: 6 }}>
          <input type="checkbox" data-testid="tts-validate-enabled" checked={settings.tts_validate_enabled !== false} onChange={(e) => void patchSettings({ tts_validate_enabled: e.target.checked })} />
          Проверять результат: слишком короткий, тихий или почти тишина → повтор, затем ошибка
        </label>
        <label style={{ display: 'block', marginTop: 6 }}>Повторов при браке
          <input className="field" type="number" min={0} max={5} data-testid="tts-retry-attempts" value={settings.tts_retry_attempts ?? 2} onChange={(e) => void patchSettings({ tts_retry_attempts: Math.max(0, Math.min(5, Number(e.target.value) || 0)) })} style={{ width: 80, marginLeft: 8 }} />
        </label>
        <label className="check" style={{ marginTop: 6 }}>
          <input type="checkbox" data-testid="tts-short-line-check" checked={settings.tts_short_line_check !== false} onChange={(e) => void patchSettings({ tts_short_line_check: e.target.checked })} />
          Короткие реплики («Да.», «Кир.», «М.»): пустая или обрезанная → повтор с другим seed
        </label>
        <label className="check" style={{ marginTop: 6 }}>
          <input type="checkbox" data-testid="tts-short-line-context" checked={!!settings.tts_short_line_context} onChange={(e) => void patchSettings({ tts_short_line_context: e.target.checked })} />
          Если не вышло — озвучить вместе с соседней фразой и вырезать своё слово (по словам распознавания, иначе по паузе). Дороже: синтез длиннее
        </label>
      </div>

      <div className="panel" style={{ marginBottom: 12 }} data-testid="garble-panel">
        <b>Детектор «каши» (распознавание речи)</b>
        <label className="check" style={{ marginTop: 8 }}>
          <input type="checkbox" data-testid="garble-enabled" checked={Boolean(settings.tts_garble_check_enabled)} onChange={(e) => void patchSettings({ tts_garble_check_enabled: e.target.checked })} />
          Проверять, не испортилась ли озвучка — распознавать каждую реплику (faster-whisper): «каша» → повтор, затем отметка «брак?»
        </label>
        <div className="muted" style={{ fontSize: 12, marginTop: 4 }} data-testid="garble-recheck-hint">Уже озвученную сцену можно проверить заново: редактор → «Перепроверить сцену».</div>
        {settings.tts_garble_check_enabled && (
          <>
            <div className={settings.tts_garble_asr_model ? 'warn' : 'err'} data-testid="garble-asr-estimate" style={{ marginTop: 6 }}>
              {settings.tts_garble_asr_model
                ? `Время: ${garbleAsrEstimate(71, settings.tts_garble_asr_device || 'cpu')} (сцена 1 «До утра»). Первая реплика после старта API ждёт загрузку модели (~20 с).`
                : 'Модель ASR не задана — работают только эвристики, озвученную «кашу» они не ловят. Укажите модель (например medium).'}
            </div>
            <label style={{ display: 'block', marginTop: 6 }}>Модель ASR
              <input className="field" data-testid="garble-asr-model" defaultValue={settings.tts_garble_asr_model ?? ''} placeholder="medium" onBlur={(e) => void patchSettings({ tts_garble_asr_model: e.target.value.trim() })} style={{ width: 160, marginLeft: 8 }} />
            </label>
            <label style={{ display: 'block', marginTop: 6 }}>Python с faster-whisper
              <input className="field" data-testid="garble-asr-python" defaultValue={settings.tts_garble_asr_python ?? ''} placeholder={String.raw`C:\pys\Python310\python.exe`} onBlur={(e) => void patchSettings({ tts_garble_asr_python: e.target.value.trim() })} style={{ width: '100%' }} />
            </label>
            <label style={{ display: 'block', marginTop: 6 }}>Устройство
              <select className="field" data-testid="garble-asr-device" value={settings.tts_garble_asr_device || 'cpu'} onChange={(e) => void patchSettings({ tts_garble_asr_device: e.target.value })} style={{ marginLeft: 8 }}>
                <option value="cpu">cpu</option>
                <option value="cuda">cuda</option>
              </select>
            </label>
          </>
        )}
      </div>

      <div className="panel" style={{ marginBottom: 12 }}>
        <b>Модель xAI и reasoning</b>
        <label style={{ display: 'block', marginTop: 10 }}>Модель
          <input className="field" defaultValue={settings.xai_model ?? 'grok-4.3-latest'} onBlur={(e) => void patchSettings({ xai_model: e.target.value })} style={{ width: '100%' }} />
        </label>
        <label style={{ display: 'block', marginTop: 10 }}>reasoning_effort
          <select value={settings.xai_reasoning_effort ?? 'low'} onChange={(e) => void patchSettings({ xai_reasoning_effort: e.target.value as 'none' | 'low' | 'medium' | 'high' })}>
            <option value="none">none</option>
            <option value="low">low (по умолчанию)</option>
            <option value="medium">medium</option>
            <option value="high">high</option>
          </select>
        </label>
      </div>

      <div className="panel" style={{ marginBottom: 12, display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
        <div>
          <b>Память GPU</b>
          <div className="muted">Выгрузить загруженную TTS-модель, собрать мусор и вызвать torch.cuda.empty_cache.</div>
          {msg && <div style={{ marginTop: 6 }}>{msg}</div>}
        </div>
        <button className="btn primary sm" type="button" disabled={busy} onClick={() => void unload()}>
          {busy ? 'Освобождаю…' : 'Освободить память GPU'}
        </button>
      </div>

      <div className="panel" style={{ marginBottom: 12 }}>
        <b>Пути моделей</b>
        <div className="muted">Веса уже скачаны на ПК. Пути можно править здесь. Если каталог не найден, приложение покажет ошибку и не упадёт; загрузка из сети отключена.</div>
        <PathField label="CustomVoice 1.7B" value={settings.qwen_customvoice_path ?? ''} hint={defaultPathHint(String.raw`D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-CustomVoice`)} onSave={(v) => void patchSettings({ qwen_customvoice_path: v })} />
        <PathField label="Base 1.7B (клонирование)" value={settings.qwen_base_path ?? ''} hint={defaultPathHint(String.raw`D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-Base`)} onSave={(v) => void patchSettings({ qwen_base_path: v })} />
        <PathField label="VoiceDesign 1.7B" value={settings.qwen_voicedesign_path ?? ''} hint={defaultPathHint(String.raw`D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-VoiceDesign`)} onSave={(v) => void patchSettings({ qwen_voicedesign_path: v })} />
        <PathField label="Stress LoRA (1.7B)" value={settings.qwen_stress_lora_path ?? ''} hint="Каталог с adapter.json и adapter.safetensors (~34.9 MB)" onSave={(v) => void patchSettings({ qwen_stress_lora_path: v })} />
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

