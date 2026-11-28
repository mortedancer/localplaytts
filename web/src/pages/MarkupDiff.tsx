import { useEffect, useMemo, useRef, useState } from 'react';
import { rangeSelect } from '@/lib/rangeSelect';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { LogoMark, IXmark, ICheck, IGrid, IEye, IList, ISettings, IHelp, ISearch } from '@/components/Icons';
import { formatUsd, formatTokens } from '@/lib/format';
import { rememberProject } from '@/lib/last-project';
import { tokenizeMarkup, tokenClassName, wordDiff } from '@/lib/markup';
import {
  acceptRequest,
  getRequest,
  listLogs,
  rejectRequest,
  type XaiDiffItem,
  type XaiRequestLog,
} from '@/api/xai-flow';
import { XAI_MODE_LABEL, type XaiMode } from '@/types/models';
import { logTokenTotals } from '@/lib/xai-tokens';
import XaiMarkupLauncher from '@/components/xai/XaiMarkupLauncher';

interface Row extends XaiDiffItem {
  accepted: boolean | null;
}

export default function MarkupDiff() {
  const { id = '' } = useParams();
  const [params] = useSearchParams();
  const nav = useNavigate();
  const requestId = params.get('request') || '';
  const [log, setLog] = useState<XaiRequestLog | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [view, setView] = useState<'split' | 'inline'>('split');
  const [filter, setFilter] = useState('');
  const [onlyChanged, setOnlyChanged] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<{ accepted: number; skipped: number } | null>(null);

  useEffect(() => {
    if (id) rememberProject(id);
    // pc-run-fixes-3 #1: a new ?request= (e.g. after «Дорасширить») is a new Diff — drop the
    // previous one's «Принято строк» panel, error, rows and log before loading.
    setDone(null);
    setError(null);
    setBusy(false);
    setLog(null);
    setRows([]);
    let cancelled = false;
    async function load() {
      try {
        let current: XaiRequestLog | null = null;
        if (requestId) current = await getRequest(requestId);
        else {
          const logs = await listLogs(id);
          current = [...logs].reverse().find((l) => l.result?.diff) || logs[0] || null;
        }
        if (cancelled) return;
        setLog(current);
        const diff = current?.result?.diff || [];
        setRows(diff.map((d) => ({ ...d, accepted: (d.rejected || d.text_changed) ? false : d.changed ? null : true })));
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : 'Не удалось загрузить diff');
      }
    }
    if (id) void load();
    return () => { cancelled = true; };
  }, [id, requestId]);

  function setAccepted(lineId: string, v: boolean) {
    setRows((rs) => rs.map((r) => (r.line_id === lineId ? { ...r, accepted: v } : r)));
  }
  // pc8: Shift+click on a checkbox accepts / un-accepts the range from the last clicked row
  const acceptAnchor = useRef<string | null>(null);
  function clickAccepted(lineId: string, v: boolean, shift: boolean, order: string[]) {
    const marks = rangeSelect(order, {}, acceptAnchor.current, lineId, v, shift);
    setRows((rs) => rs.map((r) => (r.line_id in marks ? { ...r, accepted: v } : r)));
    acceptAnchor.current = lineId;
  }

  const acceptedCount = rows.filter((r) => r.accepted === true).length;
  const rejectedCount = rows.filter((r) => r.accepted === false).length;
  const changedCount = rows.filter((r) => r.changed).length;
  const protectedCount = rows.filter((r) => r.protected).length;
  const commentDropped = rows.filter((r) => !r.protected && r.changed && /instruct\s*:/i.test(r.original || '') && !/instruct\s*:/i.test(r.proposed || '')).length;
  const filtered = useMemo(
    () => rows.filter((r) => {
      if (onlyChanged && !r.changed) return false;
      if (!filter) return true;
      const q = filter.toLowerCase();
      return (
        r.line_id.toLowerCase().includes(q)
        || (r.original || '').toLowerCase().includes(q)
        || (r.proposed || '').toLowerCase().includes(q)
      );
    }),
    [rows, filter, onlyChanged],
  );

  const added = useMemo(() => rows.reduce((n, r) => n + Math.max(0, (r.proposed || '').length - (r.original || '').length), 0), [rows]);
  const removed = useMemo(() => rows.reduce((n, r) => n + Math.max(0, (r.original || '').length - (r.proposed || '').length), 0), [rows]);

  const cost = log?.actual_cost ?? log?.estimated_cost ?? 0;
  const tok = logTokenTotals(log);
  const tokens = tok.total;
  const modeLabel = log?.mode ? (XAI_MODE_LABEL[log.mode as XaiMode] || log.mode) : 'Авторазметка';

  async function accept(mode: 'all' | 'selected') {
    if (!log) return;
    setBusy(true);
    setError(null);
    try {
      const ids = mode === 'all'
        ? rows.filter((r) => r.changed).map((r) => r.line_id)
        : rows.filter((r) => r.accepted === true).map((r) => r.line_id);
      if (mode === 'selected' && ids.length === 0) {
        setError('Выберите хотя бы одну строку');
        return;
      }
      const kind = mode === 'all' ? 'all' : 'partial';
      await acceptRequest(log.id, kind, kind === 'partial' ? ids : undefined);
      const skipped = rows.filter((r) => r.changed && !ids.includes(r.line_id)).length;
      setDone({ accepted: ids.length, skipped });
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Не удалось принять изменения');
    } finally {
      setBusy(false);
    }
  }

  async function rejectAll() {
    if (!log) return;
    setBusy(true);
    try {
      await rejectRequest(log.id);
      nav(`/project/${id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Не удалось отклонить запрос');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ height: '100%', display: 'grid', gridTemplateRows: '56px 1fr 36px' }} data-screen="diff" className="markup-diff">
      <header className="app-header">
        <Link to={`/project/${id}`} className="brand"><LogoMark /><div className="title">LocalPlayTTS</div></Link>
        <Link to={`/project/${id}`} className="btn sm ghost" data-testid="diff-back-project">← К репликам</Link>
        <span className="chip">{modeLabel}</span>
        <div className="diff-title">Изменения авторазметки</div>
        <div className="muted diff-cost">
          Факт: <b className="accent">{formatUsd(Number(cost) || 0, 3)}</b>
          {' · '}<span data-testid="diff-tokens" title={`вход ${formatTokens(tok.prompt)} · ответ ${formatTokens(tok.completion)} · рассуждения ${formatTokens(tok.reasoning)}`}>{formatTokens(Number(tokens) || 0)} ток.{tok.reasoning > 0 ? ' (вкл. рассуждения)' : ''}</span>
        </div>
        <button className="btn sm" style={{ color: 'var(--green)' }} disabled={busy || !log} title={!log ? 'Нет запроса авторазметки — откройте Diff из редактора после «Авторазметки»' : 'Принять все изменения'} onClick={() => void accept('all')}>
          <ICheck size={13} /> Принять всё
        </button>
        <button className="btn sm" disabled={busy || !log} title={!log ? 'Нет запроса авторазметки — откройте Diff из редактора после «Авторазметки»' : 'Принять отмеченные строки'} onClick={() => void accept('selected')}>
          <ICheck size={13} /> Принять выбранное
        </button>
        <button className="btn sm danger" data-action="reject-xai" disabled={busy || !log} title={!log ? 'Нет запроса авторазметки — отклонять нечего' : 'Отклонить все изменения'} onClick={() => void rejectAll()}>
          <IXmark size={13} /> Отклонить
        </button>
        <button className="icon-btn" type="button" disabled title="Справка по авторазметке будет в разделе «О программе»">
          <IHelp />
        </button>
      </header>
      <div className="diff-layout">
        <div style={{ overflow: 'auto', padding: 12 }}>
          <div className="toolbar">
            <IGrid size={14} />
            <b>Diff: оригинал → размеченный</b>
            <select value={view} onChange={(e) => setView(e.target.value as 'split' | 'inline')} aria-label="Вид сравнения">
              <option value="split">Split</option>
              <option value="inline">Inline</option>
            </select>
            <label className="check" style={{ margin: 0 }}>
              <input type="checkbox" checked={onlyChanged} onChange={(e) => setOnlyChanged(e.target.checked)} />
              Только изменённые
            </label>
            <span className="muted" data-testid="diff-scope-stats">
              {rows.length} реплик · изменены {changedCount} · отклонены {rows.filter((r) => r.rejected || r.text_changed).length}
              {protectedCount ? ` · SFX/ремарки сохранены ${protectedCount}` : ''}
              {commentDropped ? ` · комментариев снято ${commentDropped}` : ''}
            </span>
          </div>
          {error && <div className="err" role="alert" style={{ margin: '8px 0' }}>{error}</div>}
          {done && (
            <div className="panel" data-testid="diff-done" style={{ margin: '8px 0' }}>
              Принято строк: <b>{done.accepted}</b>
              {done.skipped ? <> · пропущено: <b>{done.skipped}</b></> : null}
              <div style={{ marginTop: 8 }}>
                <button className="btn primary sm" type="button" onClick={() => nav(`/project/${id}`)}>В редактор</button>
              </div>
            </div>
          )}
          {!log && !error && <div className="muted">Нет результата авторазметки. Запустите её из редактора.</div>}
          {log?.result?.coverage && (
            <div
              className={'panel' + (log.result.coverage_warning ? ' warn' : '')}
              data-testid="diff-coverage"
              style={{ margin: '8px 0', display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap' }}
            >
              <span>Покрытие разметки ({log.result.coverage.lines} реплик):</span>
              {(['stress', 'yo', 'emotion', 'pause'] as const).map((f) => (
                <span key={f} className="chip" data-testid={`coverage-${f}`}>
                  {{ stress: 'ударения', yo: 'ё', emotion: 'эмоции', pause: 'паузы' }[f]} {Math.round(100 * (log.result?.coverage?.pct[f] ?? 0))}%
                </span>
              ))}
              {log.result.expand_log_id && <span className="muted">дорасширено строк: {log.result.expand_merged ?? 0}</span>}
              {log.result.coverage_warning && (
                <>
                  <div className="warn" role="status" data-testid="diff-coverage-warning" style={{ flexBasis: '100%' }}>{log.result.coverage_warning}</div>
                  {log.result.coverage.sparse_line_ids.length > 0 && (
                    <XaiMarkupLauncher
                      projectId={id}
                      lineIds={log.result.coverage.sparse_line_ids}
                      scope="selection"
                      mode="expand"
                      label={`Дорасширить слабые строки (${log.result.coverage.sparse_line_ids.length})`}
                      className="btn sm"
                    />
                  )}
                </>
              )}
            </div>
          )}
          <table className="diff-table">
            <tbody>
              {filtered.map((r, i) => (
                <tr key={r.line_id} data-line-id={r.line_id} className={r.protected ? 'protected' : (r.changed ? 'changed' : '')} data-protected={r.protected ? '1' : undefined}>
                  <td className="ln">{i + 1}</td>
                  {view === 'split' && (
                    <td className="muted">
                      <DiffSide text={r.original || ''} side="left" other={r.protected ? (r.original || '') : (r.proposed || '')} />
                    </td>
                  )}
                  <td>
                    <DiffSide text={r.protected ? (r.original || r.proposed || '') : (r.proposed || '')} side="right" other={r.protected ? (r.original || '') : (r.original || '')} markup={!r.protected} />
                    {r.protected && <div className="tag" data-testid={`diff-protected-${r.line_id}`} style={{ marginTop: 4 }}>сохранено (SFX / ремарка)</div>}
                    {r.character_changed && <div className="tag" style={{ marginTop: 4 }}>смена персонажа</div>}
                    {r.proposed_character && !r.character_changed ? <div className="muted" style={{ marginTop: 4 }}>{r.proposed_character}</div> : null}
                    {(r.rejected || r.text_changed) && <div className="err" style={{ marginTop: 4 }}>строка отклонена: изменены слова</div>}
                    {(r.warnings || []).map((w) => <div key={w} className="muted" style={{ marginTop: 2 }}>{w}</div>)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <aside className="side-changes">
          <div className="page-head"><b>Изменения в строках</b> <span className="badge">{changedCount}</span></div>
          <label className="search"><ISearch size={13} /><input placeholder="Фильтр по строкам..." value={filter} onChange={(e) => setFilter(e.target.value)} /></label>
          {filtered.map((r, i) => (
            <div key={r.line_id} className="change-item">
              <input
                type="checkbox"
                checked={r.accepted === true}
                onChange={() => { /* onClick (needs shiftKey) */ }}
                onClick={(e) => clickAccepted(r.line_id, (e.currentTarget as HTMLInputElement).checked, e.shiftKey, filtered.map((x) => x.line_id))}
                data-testid={`diff-accept-${r.line_id}`}
                title="Shift+щелчок — диапазон"
                aria-label={`Выбрать строку ${i + 1}`}
              />
              <span className="muted">{i + 1}</span>
              <span className={r.character_changed ? 'add' : r.changed ? 'add' : 'muted'}>
                {r.character_changed ? '~ персонаж' : r.changed ? '~ правка' : '= без изменений'}
              </span>
              <span style={{ marginLeft: 'auto', display: 'flex', gap: 4 }}>
                <button className="btn sm" style={{ color: 'var(--green)' }} type="button" onClick={() => setAccepted(r.line_id, true)}>Принять</button>
                <button className="btn sm danger" type="button" onClick={() => setAccepted(r.line_id, false)}>Отклонить</button>
              </span>
            </div>
          ))}
          <div className="muted" style={{ marginTop: 10 }}>Выбрано: {acceptedCount} из {rows.length}</div>
          <div>Принять: <b className="ok">{acceptedCount}</b> · Отклонить: <b className="err">{rejectedCount}</b></div>
        </aside>
      </div>
      <footer className="status-bar">
        <span>Всего строк: {rows.length}</span>
        <span>Строк с изменениями: {changedCount}</span>
        <span>Добавлено символов: {added}</span>
        <span>Удалено символов: {removed}</span>
        <span className="sp">Запрос: {log?.id ? log.id.slice(0, 8) : 'нет'}</span>
        <span className="icon-disabled" title="Только просмотр"><IEye size={12} /></span>
        <span className="icon-disabled" title="Список строк слева"><IList size={12} /></span>
        <Link to="/settings?tab=xai" className="icon-btn" aria-label="Настройки xAI" title="Настройки xAI"><ISettings size={12} /></Link>
      </footer>
    </div>
  );
}

function DiffSide({ text, side, other, markup }: { text: string; side: 'left' | 'right'; other: string; markup?: boolean }) {
  const { left, right } = wordDiff(side === 'left' ? text : other, side === 'left' ? other : text);
  const tokens = side === 'left' ? left : right;
  if (markup) {
    // Markup tags highlighted; word-level add/del wrapped around them.
    const pieces = tokenizeMarkup(text);
    return (
      <span className="diff-text" data-testid="diff-proposed">
        {pieces.map((t, i) =>
          t.kind === 'text' ? (
            <span key={i}>{t.raw}</span>
          ) : (
            <span key={i} className={tokenClassName(t.kind)} data-kind={t.kind}>{t.raw}</span>
          ),
        )}
        {tokens.some((t) => t.kind === 'add') && <span className="sr-only">есть вставки</span>}
      </span>
    );
  }
  return (
    <span className="diff-text" data-testid={side === 'left' ? 'diff-original' : 'diff-proposed'}>
      {tokens.map((t, i) => (
        <span key={i} className={t.kind === 'same' ? undefined : t.kind === 'add' ? 'diff-add' : 'diff-del'}>{t.raw}</span>
      ))}
    </span>
  );
}
