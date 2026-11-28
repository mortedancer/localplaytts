/**
 * pc-run-fixes-6 (maintainer: «хочу услышать голос до озвучки сцены»): the voices library inside the
 * character profile and the voice wizard. Every voice has «Прослушать» — the character's own line
 * or any text — and «Назначить» (one click, saved at once). The last 4 results stay in a compare
 * strip (kept per character for the session) and can be played one after another.
 * Fish voices (Drama 3 · Runpod, description + seed) come from GET /voices/fish; their preview is
 * paid, cached by params and capped by the Runpod hard limit (server side).
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import {
  assignFishVoice,
  clearPreviewCache,
  fishSampleUrl,
  importFishVoices,
  listFishVoices,
  patchCharacter,
  pinTake,
  previewCacheStats,
  previewVoice,
  warmupEngine,
  type FishVoice,
} from '@/api/production';
import { useListenStatus } from '@/lib/useListenStatus';
import type { Character, Line } from '@/types/models';
import { PRESET_SPEAKERS, PREVIEW_PHRASE_RU, normMode } from '@/lib/voice-modes';
import { IPlay } from '@/components/Icons';

export const COMPARE_MAX = 4;

export interface CompareItem {
  key: string; // 'fish:<id>' | 'qwen:<speaker>'
  label: string;
  kind: 'fish' | 'qwen';
  url: string;
  text: string;
  cached?: boolean;
  usd?: number;
  /** data/previews name: can be pinned as the character's voice */
  previewName?: string;
  /** the free sample shipped with the voice */
  sample?: boolean;
}

/** Newest last, one entry per voice, at most COMPARE_MAX (oldest dropped). */
export function pushCompare(list: CompareItem[], item: CompareItem, max = COMPARE_MAX): CompareItem[] {
  const rest = list.filter((x) => x.key !== item.key);
  return [...rest, item].slice(-max);
}

/** Text for a ready Qwen voice: no markup tags read aloud. */
export function plainText(s: string): string {
  return s.replace(/\[[^\]]*\]|<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
}

function storageKey(projectId: string, characterId: string) {
  return `voicelib:${projectId}:${characterId}`;
}

function loadStrip(projectId: string, characterId: string): CompareItem[] {
  try {
    const raw = sessionStorage.getItem(storageKey(projectId, characterId));
    const v = raw ? (JSON.parse(raw) as CompareItem[]) : [];
    return Array.isArray(v) ? v.slice(-COMPARE_MAX) : [];
  } catch {
    return [];
  }
}

export function assignedKey(vp: Character['voice_profile'] | null | undefined): string | null {
  const v = vp || {};
  const mode = normMode(v.mode);
  if (mode === 'fish_design' && v.fish_voice_id) return `fish:${v.fish_voice_id}`;
  if (mode === 'custom_voice' && v.qwen_speaker) return `qwen:${v.qwen_speaker}`;
  return null;
}

export default function VoiceLibrary({
  projectId, character, lines, testPrefix = 'lib', onAssigned,
}: {
  projectId: string;
  character: Character;
  lines: Line[];
  testPrefix?: string;
  onAssigned: (ch: Character, label: string) => void;
}) {
  const own = useMemo(
    () => lines.filter((l) => l.character_id === character.id && (l.marked_text || l.original_text || '').trim()).slice(0, 12),
    [lines, character.id],
  );
  const [source, setSource] = useState<string>(own[0] ? `line:${own[0].id}` : 'phrase');
  const [custom, setCustom] = useState('');
  const [fish, setFish] = useState<FishVoice[]>([]);
  const [fishFolder, setFishFolder] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  const [assigning, setAssigning] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [strip, setStrip] = useState<CompareItem[]>(() => loadStrip(projectId, character.id));
  const [tab, setTab] = useState<'all' | 'fish' | 'qwen'>('all');
  const [pinning, setPinning] = useState<string | null>(null);
  const [cache, setCache] = useState<{ files: number; bytes: number; paid_files?: number; paid_usd?: number } | null>(null);
  const busyLabel = useListenStatus(busy !== null);
  const audios = useRef<Record<string, HTMLAudioElement | null>>({});
  const current = assignedKey(character.voice_profile);

  useEffect(() => {
    let alive = true;
    listFishVoices()
      .then((r) => { if (alive) { setFish(r.voices); setFishFolder(r.folder); } })
      .catch(() => undefined);
    return () => { alive = false; };
  }, []);

  useEffect(() => { setStrip(loadStrip(projectId, character.id)); }, [projectId, character.id]);
  useEffect(() => {
    // §13.6 #3: the ready voices' model starts loading as soon as the library is open
    void warmupEngine('custom_voice');
    previewCacheStats().then(setCache).catch(() => undefined);
  }, []);
  useEffect(() => {
    try { sessionStorage.setItem(storageKey(projectId, character.id), JSON.stringify(strip)); } catch { /* quota */ }
  }, [strip, projectId, character.id]);
  useEffect(() => {
    if (source === 'phrase' && own[0]) setSource(`line:${own[0].id}`);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [own.length]);

  function sampleText(): string {
    if (source === 'custom') return custom.trim();
    if (source.startsWith('line:')) {
      const l = own.find((x) => `line:${x.id}` === source);
      if (l) return (l.marked_text || l.original_text || '').trim();
    }
    return '';
  }

  function play(key: string) {
    window.setTimeout(() => { void audios.current[key]?.play().catch(() => undefined); }, 0);
  }

  async function listen(kind: 'fish' | 'qwen', id: string, label: string) {
    const key = `${kind}:${id}`;
    const raw = sampleText();
    if (source === 'custom' && !raw) { setErr('впишите свой текст'); return; }
    setBusy(key);
    setErr(null);
    try {
      const res = kind === 'fish'
        ? await previewVoice({ fish_voice_id: id, text: raw || undefined, project_id: projectId })
        : await previewVoice({ mode: 'custom_voice', speaker: id, text: plainText(raw) || undefined });
      setStrip((s) => pushCompare(s, { key, label, kind, url: res.url, text: res.text || raw || PREVIEW_PHRASE_RU, cached: res.cached, usd: res.usd, previewName: res.name }));
      previewCacheStats().then(setCache).catch(() => undefined);
      if (kind === 'fish' && res.usd) setNote(`Runpod: ≈ $${res.usd.toFixed(4)} за прослушивание · за сегодня ≈ $${(res.spent_today_usd ?? 0).toFixed(4)} из $${res.limit_usd ?? '?'}`);
      play(key);
    } catch (e) {
      setErr(`${label}: ${e instanceof Error ? e.message : 'не удалось'}`);
    } finally {
      setBusy(null);
    }
  }

  function playSample(v: FishVoice) {
    const key = `fish:${v.id}`;
    setStrip((s) => pushCompare(s, { key, label: v.name, kind: 'fish', url: fishSampleUrl(v.id), text: 'образец из набора', sample: true }));
    play(key);
  }

  async function pin(x: CompareItem) {
    if (!x.previewName) return;
    setPinning(x.key);
    setErr(null);
    try {
      const ch = await pinTake(projectId, character.id, { preview: x.previewName });
      onAssigned(ch, `дубль «${x.label}»`);
    } catch (e) {
      setErr(`${x.label}: ${e instanceof Error ? e.message : 'не удалось закрепить'}`);
    } finally {
      setPinning(null);
    }
  }

  const [clearPaid, setClearPaid] = useState(false);
  async function clearCache() {
    try {
      const r = await clearPreviewCache(clearPaid);
      setNote(`Кэш прослушиваний очищен: ${r.removed} файлов, ${(r.freed_bytes / 1048576).toFixed(1)} МБ${r.paid_kept ? ` · платные сохранены: ${r.paid_kept}` : ''}`);
      setStrip((s) => (clearPaid ? [] : s.filter((x) => JSON.stringify(x).includes('/f-'))));
      previewCacheStats().then(setCache).catch(() => undefined);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'не удалось очистить');
    }
  }

  async function assign(kind: 'fish' | 'qwen', id: string, label: string) {
    const key = `${kind}:${id}`;
    setAssigning(key);
    setErr(null);
    try {
      const ch = kind === 'fish'
        ? await assignFishVoice(projectId, character.id, id)
        : await patchCharacter(projectId, character.id, {
          voice_profile: { ...(character.voice_profile || {}), mode: 'custom_voice', qwen_speaker: id },
        });
      onAssigned(ch, label);
    } catch (e) {
      setErr(`${label}: ${e instanceof Error ? e.message : 'не удалось назначить'}`);
    } finally {
      setAssigning(null);
    }
  }

  function playAll() {
    const keys = strip.map((x) => x.key);
    keys.forEach((k, i) => {
      const el = audios.current[k];
      const next = keys[i + 1];
      if (el) el.onended = next ? () => { void audios.current[next]?.play().catch(() => undefined); } : null;
    });
    if (keys[0]) {
      const first = audios.current[keys[0]];
      if (first) { first.currentTime = 0; void first.play().catch(() => undefined); }
    }
  }

  async function reimport() {
    setErr(null);
    try {
      const r = await importFishVoices();
      const l = await listFishVoices();
      setFish(l.voices);
      setNote(`Импорт голосов Fish: новых ${r.added.length}, обновлено ${r.updated.length}, без изменений ${r.unchanged.length}${r.errors.length ? `, ошибок ${r.errors.length}` : ''}`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'не удалось импортировать');
    }
  }

  const row = (kind: 'fish' | 'qwen', id: string, label: string, sub: string, extra?: string, fv?: FishVoice) => {
    const key = `${kind}:${id}`;
    const isCurrent = current === key;
    return (
      <div key={key} className={'vlib-row' + (isCurrent ? ' current' : '')} data-testid={`${testPrefix}-voice-${kind}-${id}`}>
        <div className="vlib-name">
          <b>{label}</b>
          {kind === 'fish' && <span className="vlib-badge fish" title={fv?.kind === 'anchored' ? 'Описание + seed → дубль; дубль закреплён как образец, все реплики идут от него' : 'Описание + seed, без образца'}>{fv?.kind === 'anchored' ? 'Fish · дубль закреплён' : 'Fish · по описанию'}</span>}
          {isCurrent && <span className="vlib-badge ok" data-testid={`${testPrefix}-current-${kind}-${id}`}>✓ назначен</span>}
          <div className="dim vlib-sub">{sub}{extra ? <span> · {extra}</span> : null}</div>
        </div>
        <div className="vlib-actions">
          {fv?.has_sample && (
            <button type="button" className="btn ghost sm" onClick={() => playSample(fv)} data-testid={`${testPrefix}-sample-${id}`} title="Готовый образец из набора — бесплатно, сразу">
              <IPlay size={12} /> Образец
            </button>
          )}
          <button type="button" className="btn sm" disabled={busy !== null} onClick={() => void listen(kind, id, label)} data-testid={`${testPrefix}-listen-${kind}-${id}`} title={kind === 'fish' ? 'Произнести выбранный текст этим голосом (Runpod, платно; повтор — из кэша)' : 'Произнести выбранный текст этим голосом'}>
            <IPlay size={12} /> {busy === key ? busyLabel : 'Прослушать'}
          </button>
        </div>
        <button type="button" className={'btn sm' + (isCurrent ? ' ghost' : ' primary')} disabled={isCurrent || assigning !== null} onClick={() => void assign(kind, id, label)} data-testid={`${testPrefix}-assign-${kind}-${id}`}>
          {isCurrent ? 'Назначен' : assigning === key ? 'Назначаю…' : 'Назначить'}
        </button>
      </div>
    );
  };

  return (
    <div className="voice-library" data-testid={`${testPrefix}-library`}>
      <div className="vlib-text">
        <span className="muted">Что произнести:</span>
        <select className="field" value={source} onChange={(e) => setSource(e.target.value)} data-testid={`${testPrefix}-text-source`} aria-label="Текст для прослушивания">
          {own.map((l, i) => {
            const t = (l.marked_text || l.original_text || '').trim();
            return <option key={l.id} value={`line:${l.id}`}>Реплика {i + 1}: «{t.length > 50 ? t.slice(0, 49) + '…' : t}»</option>;
          })}
          <option value="phrase">Пробная фраза (одна для всех)</option>
          <option value="custom">Свой текст…</option>
        </select>
        {source === 'custom' && (
          <input className="field" value={custom} onChange={(e) => setCustom(e.target.value.slice(0, 300))} placeholder="Впишите фразу" data-testid={`${testPrefix}-custom-text`} />
        )}
      </div>

      {strip.length > 0 && (
        <div className="vlib-compare" data-testid={`${testPrefix}-compare`}>
          <div className="vlib-compare-head">
            <b>Сравнение</b>
            <span className="muted">последние {strip.length} из {COMPARE_MAX}</span>
            <button type="button" className="btn sm" onClick={playAll} data-testid={`${testPrefix}-compare-play-all`}><IPlay size={12} /> По очереди</button>
            <button type="button" className="btn ghost sm" onClick={() => setStrip([])} data-testid={`${testPrefix}-compare-clear`}>Очистить</button>
          </div>
          <div className="vlib-compare-items">
            {strip.map((x, i) => {
              const [kind, id] = [x.kind, x.key.slice(x.key.indexOf(':') + 1)];
              const isCurrent = current === x.key;
              return (
                <div key={x.key} className={'vlib-card' + (isCurrent ? ' current' : '')} data-testid={`${testPrefix}-compare-${i}`} data-key={x.key}>
                  <div className="vlib-card-title"><b>{x.label}</b>{x.cached ? <span className="dim"> · из кэша</span> : null}</div>
                  <div className="dim vlib-card-text" title={x.text}>«{x.text}»</div>
                  <audio controls src={x.url} ref={(el) => { audios.current[x.key] = el; }} data-testid={`${testPrefix}-compare-audio-${i}`} />
                  <div className="vlib-card-actions">
                    <button type="button" className={'btn sm' + (isCurrent ? ' ghost' : ' primary')} disabled={isCurrent || assigning !== null} onClick={() => void assign(kind, id, x.label)} data-testid={`${testPrefix}-compare-assign-${i}`}>
                      {isCurrent ? '✓ Назначен' : 'Назначить'}
                    </button>
                    {x.previewName && (
                      <button type="button" className="btn ghost sm" disabled={pinning !== null} onClick={() => void pin(x)} data-testid={`${testPrefix}-compare-pin-${i}`} title="Этот дубль станет образцом голоса персонажа: все реплики пойдут от него (клон на Runpod). Прежний образец сохранится.">
                        {pinning === x.key ? 'Закрепляю…' : 'Закрепить дубль как голос'}
                      </button>
                    )}
                    <button type="button" className="icon-btn" aria-label="Убрать из сравнения" onClick={() => setStrip((s) => s.filter((y) => y.key !== x.key))}>×</button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {err && <div className="err" role="alert" data-testid={`${testPrefix}-error`}>{err}</div>}
      {note && <div className="muted" data-testid={`${testPrefix}-note`} style={{ fontSize: 12 }}>{note}</div>}

      <div className="vlib-tabs" role="tablist">
        {([['all', 'Все'], ['fish', `Fish · Drama 3 (${fish.length})`], ['qwen', `Готовые Qwen (${PRESET_SPEAKERS.length})`]] as const).map(([k, t]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} className={'chip' + (tab === k ? ' active' : '')} onClick={() => setTab(k)} data-testid={`${testPrefix}-tab-${k}`}>{t}</button>
        ))}
      </div>

      {tab !== 'qwen' && (
        <div className="vlib-group" data-testid={`${testPrefix}-fish-list`}>
          <div className="vlib-group-head">
            <b>Голоса Fish (Drama 3, Runpod)</b>
            <span className="dim">описание + seed, без клона; прослушивание платное, повтор — из кэша</span>
            <button type="button" className="btn ghost sm" onClick={() => void reimport()} data-testid={`${testPrefix}-fish-import`}>Импортировать из папки</button>
          </div>
          {fish.length === 0 ? (
            <div className="muted" data-testid={`${testPrefix}-fish-empty`} style={{ fontSize: 12 }}>
              Готовых голосов Fish пока нет. Положите JSON-файлы в {fishFolder || 'папку voices_fish'} и нажмите «Импортировать из папки».
            </div>
          ) : fish.map((v) => row('fish', v.id, v.name, v.description, `seed ${v.seed}`, v))}
        </div>
      )}
      {busy !== null && <div className="muted" data-testid={`${testPrefix}-busy`} style={{ fontSize: 12 }}>{busyLabel}</div>}
      {tab !== 'fish' && (
        <div className="vlib-group" data-testid={`${testPrefix}-qwen-list`}>
          <div className="vlib-group-head"><b>Готовые голоса Qwen</b><span className="dim">CustomVoice, локально, бесплатно</span></div>
          {PRESET_SPEAKERS.map((s) => row('qwen', s.id, s.name, s.tags))}
        </div>
      )}
      <div className="vlib-footer muted">
        <span data-testid={`${testPrefix}-cache`}>Кэш прослушиваний: {cache ? `${cache.files} файлов, ${(cache.bytes / 1048576).toFixed(1)} МБ` : '—'}</span>
        {!!cache?.paid_files && (
          <label style={{ fontSize: 12 }} data-testid={`${testPrefix}-cache-paid`}>
            <input type="checkbox" checked={clearPaid} onChange={(e) => setClearPaid(e.target.checked)} /> и платные ({cache.paid_files} файлов, ≈${(cache.paid_usd ?? 0).toFixed(3)})
          </label>
        )}
        <button type="button" className="btn ghost sm" onClick={() => void clearCache()} data-testid={`${testPrefix}-cache-clear`}>Очистить кэш</button>
      </div>
    </div>
  );
}
