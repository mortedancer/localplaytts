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
import { xaiModeLabels, type XaiMode } from '@/types/models';
import { logTokenTotals } from '@/lib/xai-tokens';
import XaiMarkupLauncher from '@/components/xai/XaiMarkupLauncher';
import { t as tu } from '@/i18n';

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
    // pc-run-fixes-3 #1: a new ?request= (e.g. after «Expand the rest») is a new Diff — drop the
    // previous one's «Lines accepted» panel, error, rows and log before loading.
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
        if (!cancelled) setError(e instanceof Error ? e.message : tu('s.bd07eac00d'));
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
  const modeLabel = log?.mode ? (xaiModeLabels()[log.mode as XaiMode] || log.mode) : tu('s.1a8cf50452');

  async function accept(mode: 'all' | 'selected') {
    if (!log) return;
    setBusy(true);
    setError(null);
    try {
      const ids = mode === 'all'
        ? rows.filter((r) => r.changed).map((r) => r.line_id)
        : rows.filter((r) => r.accepted === true).map((r) => r.line_id);
      if (mode === 'selected' && ids.length === 0) {
        setError(tu('s.2a0568a988'));
        return;
      }
      const kind = mode === 'all' ? 'all' : 'partial';
      await acceptRequest(log.id, kind, kind === 'partial' ? ids : undefined);
      const skipped = rows.filter((r) => r.changed && !ids.includes(r.line_id)).length;
      setDone({ accepted: ids.length, skipped });
    } catch (e) {
      setError(e instanceof Error ? e.message : tu('s.78efa29df9'));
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
      setError(e instanceof Error ? e.message : tu('s.57c4df321d'));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ height: '100%', display: 'grid', gridTemplateRows: '56px 1fr 36px' }} data-screen="diff" className="markup-diff">
      <header className="app-header">
        <Link to={`/project/${id}`} className="brand"><LogoMark /><div className="title">LocalPlayTTS</div></Link>
        <Link to={`/project/${id}`} className="btn sm ghost" data-testid="diff-back-project">{tu('s.11d68117e0')}</Link>
        <span className="chip">{modeLabel}</span>
        <div className="diff-title">{tu('s.d7415b2cb9')}</div>
        <div className="muted diff-cost">
          {tu('s.c35f517b31')}{' '}<b className="accent">{formatUsd(Number(cost) || 0, 3)}</b>
          {' · '}<span data-testid="diff-tokens" title={tu('t.38a5279602', { p0: formatTokens(tok.prompt), p1: formatTokens(tok.completion), p2: formatTokens(tok.reasoning) })}>{formatTokens(Number(tokens) || 0)} {tu('s.6b58696d82')} {tok.reasoning > 0 ? tu('s.a4a411b3fe') : ''}</span>
        </div>
        <button className="btn sm" style={{ color: 'var(--green)' }} disabled={busy || !log} title={!log ? tu('s.a402abf8dc') : tu('s.39b06a0fa4')} onClick={() => void accept('all')}>
          <ICheck size={13} /> {tu('s.b37a64bca5')}</button>
        <button className="btn sm" disabled={busy || !log} title={!log ? tu('s.a402abf8dc') : tu('s.8689d925aa')} onClick={() => void accept('selected')}>
          <ICheck size={13} /> {tu('s.e709f66fd1')}</button>
        <button className="btn sm danger" data-action="reject-xai" disabled={busy || !log} title={!log ? tu('s.4f653ab34a') : tu('s.6289a3f443')} onClick={() => void rejectAll()}>
          <IXmark size={13} /> {tu('s.5047a06986')}</button>
        <button className="icon-btn" type="button" disabled title={tu('s.19cb23aaa3')}>
          <IHelp />
        </button>
      </header>
      <div className="diff-layout">
        <div style={{ overflow: 'auto', padding: 12 }}>
          <div className="toolbar">
            <IGrid size={14} />
            <b>{tu('s.a93a145070')}</b>
            <select value={view} onChange={(e) => setView(e.target.value as 'split' | 'inline')} aria-label={tu('s.64ca911194')}>
              <option value="split">Split</option>
              <option value="inline">Inline</option>
            </select>
            <label className="check" style={{ margin: 0 }}>
              <input type="checkbox" checked={onlyChanged} onChange={(e) => setOnlyChanged(e.target.checked)} />
              {tu('s.ad30271d00')}</label>
            <span className="muted" data-testid="diff-scope-stats">
              {rows.length} {tu('s.ec3515c22d')} {changedCount} {tu('s.e16c09adc6')} {rows.filter((r) => r.rejected || r.text_changed).length}
              {protectedCount ? tu('t.073fb26060', { p0: protectedCount }) : ''}
              {commentDropped ? tu('t.cdcec8f671', { p0: commentDropped }) : ''}
            </span>
          </div>
          {error && <div className="err" role="alert" style={{ margin: '8px 0' }}>{error}</div>}
          {done && (
            <div className="panel" data-testid="diff-done" style={{ margin: '8px 0' }}>
              {tu('s.b89c091dc7')}{' '}<b>{done.accepted}</b>
              {done.skipped ? <> {tu('s.4666c3d770')}{' '}<b>{done.skipped}</b></> : null}
              <div style={{ marginTop: 8 }}>
                <button className="btn primary sm" type="button" onClick={() => nav(`/project/${id}`)}>{tu('s.f4c68ff320')}</button>
              </div>
            </div>
          )}
          {!log && !error && <div className="muted">{tu('s.a806b587f3')}</div>}
          {log?.result?.coverage && (
            <div
              className={'panel' + (log.result.coverage_warning ? ' warn' : '')}
              data-testid="diff-coverage"
              style={{ margin: '8px 0', display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap' }}
            >
              <span>{tu('s.7d1a8df1ec')}{log.result.coverage.lines} {tu('s.180848d012')}</span>
              {(['stress', 'yo', 'emotion', 'pause'] as const).map((f) => (
                <span key={f} className="chip" data-testid={`coverage-${f}`}>
                  {{ stress: tu('s.34d3aa78c4'), yo: tu('s.6baaabf049'), emotion: tu('s.f7bfd684d6'), pause: tu('s.c3f8aec721') }[f]} {Math.round(100 * (log.result?.coverage?.pct[f] ?? 0))}%
                </span>
              ))}
              {log.result.expand_log_id && <span className="muted">{tu('s.b3125ded50')} {log.result.expand_merged ?? 0}</span>}
              {log.result.coverage_warning && (
                <>
                  <div className="warn" role="status" data-testid="diff-coverage-warning" style={{ flexBasis: '100%' }}>{log.result.coverage_warning}</div>
                  {log.result.coverage.sparse_line_ids.length > 0 && (
                    <XaiMarkupLauncher
                      projectId={id}
                      lineIds={log.result.coverage.sparse_line_ids}
                      scope="selection"
                      mode="expand"
                      label={tu('t.3cdb138994', { p0: log.result.coverage.sparse_line_ids.length })}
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
                    {r.protected && <div className="tag" data-testid={`diff-protected-${r.line_id}`} style={{ marginTop: 4 }}>{tu('s.779a36200c')}</div>}
                    {r.character_changed && <div className="tag" style={{ marginTop: 4 }}>{tu('s.99fd92da39')}</div>}
                    {r.proposed_character && !r.character_changed ? <div className="muted" style={{ marginTop: 4 }}>{r.proposed_character}</div> : null}
                    {(r.rejected || r.text_changed) && <div className="err" style={{ marginTop: 4 }}>{tu('s.12323af833')}</div>}
                    {(r.warnings || []).map((w) => <div key={w} className="muted" style={{ marginTop: 2 }}>{w}</div>)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <aside className="side-changes">
          <div className="page-head"><b>{tu('s.7996a77902')}</b> <span className="badge">{changedCount}</span></div>
          <label className="search"><ISearch size={13} /><input placeholder={tu('s.71a1373d60')} value={filter} onChange={(e) => setFilter(e.target.value)} /></label>
          {filtered.map((r, i) => (
            <div key={r.line_id} className="change-item">
              <input
                type="checkbox"
                checked={r.accepted === true}
                onChange={() => { /* onClick (needs shiftKey) */ }}
                onClick={(e) => clickAccepted(r.line_id, (e.currentTarget as HTMLInputElement).checked, e.shiftKey, filtered.map((x) => x.line_id))}
                data-testid={`diff-accept-${r.line_id}`}
                title={tu('s.67271a3c8b')}
                aria-label={tu('t.29fb40c51f', { p0: i + 1 })}
              />
              <span className="muted">{i + 1}</span>
              <span className={r.character_changed ? 'add' : r.changed ? 'add' : 'muted'}>
                {r.character_changed ? tu('s.4b7e38c274') : r.changed ? tu('s.a51bffd981') : tu('s.0eb9e2f5eb')}
              </span>
              <span style={{ marginLeft: 'auto', display: 'flex', gap: 4 }}>
                <button className="btn sm" style={{ color: 'var(--green)' }} type="button" onClick={() => setAccepted(r.line_id, true)}>{tu('s.8b9ab48183')}</button>
                <button className="btn sm danger" type="button" onClick={() => setAccepted(r.line_id, false)}>{' '}{tu('s.5047a06986')}</button>
              </span>
            </div>
          ))}
          <div className="muted" style={{ marginTop: 10 }}>{tu('s.e3c7726b13')} {acceptedCount} {tu('s.beed168817')} {rows.length}</div>
          <div>{tu('s.1b2faf4742')}{' '}<b className="ok">{acceptedCount}</b> {tu('s.5d719c4111')}{' '}<b className="err">{rejectedCount}</b></div>
        </aside>
      </div>
      <footer className="status-bar">
        <span>{tu('s.1d2a444ba6')} {rows.length}</span>
        <span>{tu('s.2e8e3b6f4b')} {changedCount}</span>
        <span>{tu('s.2ae0c5631d')} {added}</span>
        <span>{tu('s.934548d640')} {removed}</span>
        <span className="sp">{tu('s.1901bd3c29')} {log?.id ? log.id.slice(0, 8) : tu('s.ced07fd144')}</span>
        <span className="icon-disabled" title={tu('s.f42958d311')}><IEye size={12} /></span>
        <span className="icon-disabled" title={tu('s.f7d3a3803a')}><IList size={12} /></span>
        <Link to="/settings?tab=xai" className="icon-btn" aria-label={tu('s.4c380bd4ba')} title={tu('s.4c380bd4ba')}><ISettings size={12} /></Link>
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
        {tokens.some((t) => t.kind === 'add') && <span className="sr-only">{tu('s.ecd5f26ee8')}</span>}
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
