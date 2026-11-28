import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import type { ReactNode } from 'react';
import { useEffect, useRef, useState } from 'react';
import { api } from '@/api/client';
import { getQueueState, jobIsActive, listAllJobs, mapJobStatus, type EnrichedJob } from '@/api/production';
import { useAppState } from '@/store/AppState';
import type { SystemStatus } from '@/types/models';
import { useLocaleOptional } from '@/i18n/LocaleProvider';
import {
  IBell, IFolder, IHelp, IMenu, IMic, IMoon, ISettings, ISun, IClock, IGpu, ITemp,
  LogoMark, LogoMasks, ISearch, IImport, IBook, IList, IUsers, IWave,
} from './Icons';
import { t as tu } from '@/i18n';

export function Brand({ wordmark, masks = false }: { wordmark?: 'ru' | 'en' | 'both'; masks?: boolean }) {
  const { locale } = useLocaleOptional();
  const mark = wordmark ?? (locale === 'ru' ? 'ru' : 'en');
  return (
    <NavLink to="/" className="brand" data-testid="app-brand">
      {masks ? <LogoMasks /> : <LogoMark />}
      <div>
        {mark !== 'en' && <div className="title">{tu('app.wordmark')}</div>}
        {mark !== 'ru' && <div className={mark === 'both' ? 'sub' : 'title'}>LocalPlayTTS</div>}
      </div>
    </NavLink>
  );
}

export function EngineSideFooter({ status, showVersion = false }: { status?: SystemStatus | null; showVersion?: boolean }) {
  if (!status) return null;
  const lines: string[] = [];
  if (status.backend) {
    const parts = [status.backend];
    if (status.qwen_model_size) parts.push(status.qwen_model_size);
    if (status.voice_mode) parts.push(status.voice_mode);
    lines.push(tu('t.13531c095f', { p0: parts.join(' · ') }));
  }
  const gpu = status.gpu_available
    ? (status.gpu_name || status.device || status.gpu_label)
    : (status.gpu_label || status.label || (status.gpu_name ? status.gpu_name : tu('s.fdc64e6ca7')));
  if (gpu) lines.push(`GPU: ${gpu}`);
  if (showVersion && (status.version || status.engine_version)) {
    lines.push(`v${status.version || status.engine_version}`);
  }
  if (!lines.length && !status.garble_warning) return null;
  return (
    <div data-testid="engine-footer">
      {lines.map((line) => <div key={line}>{line}</div>)}
      {status.garble_warning && (
        <div className="warn" data-testid="engine-garble-warning" title={status.garble_warning}>
          {tu('s.1fffc6f3f2')}</div>
      )}
    </div>
  );
}

/** Local app: no user account. Kept as a no-op export so existing imports compile. */
export function UserChip({ name, sub }: { name?: string; sub?: string }) {
  if (!name) return null;
  return (
    <button className="user-chip" type="button" aria-label={name}>
      <span className="avatar">{name.slice(0, 1)}</span>
      <span>
        <div>{name}</div>
        {sub && <div className="dim" style={{ fontSize: 11 }}>{sub}</div>}
      </span>
    </button>
  );
}

export function ThemeToggle() {
  const { theme, toggleTheme } = useAppState();
  return (
    <button className="icon-btn" onClick={toggleTheme} aria-label={tu('s.553c45f1b8')} data-testid="theme-toggle" title={tu('s.ce9c6bd50a')}>
      {theme === 'dark' ? <IMoon /> : <ISun />}
    </button>
  );
}

export function HelpButton() {
  const nav = useNavigate();
  const here = useLocation().pathname === '/about';
  return (
    <button
      className="icon-btn"
      type="button"
      aria-label={tu('s.6a45cef900')}
      title={here ? tu('s.74dae8f787') : tu('s.6a45cef900')}
      aria-current={here ? 'page' : undefined}
      data-testid="help-button"
      onClick={() => nav('/about')}
    >
      <IHelp />
    </button>
  );
}

export interface NavItem {
  to: string;
  label: string;
  icon: ReactNode;
  end?: boolean;
  /** indented under the previous section (settings tabs, the open project) */
  sub?: boolean;
  /** a small heading drawn above this item */
  section?: string;
  testId?: string;
}

export function appNav(): NavItem[] {
  return [
  { to: '/', label: tu('s.b90d9f72b4'), icon: <IFolder />, end: true },
  { to: '/import', label: tu('s.3f8c55176b'), icon: <IImport /> },
  { to: '/voices', label: tu('s.d7b43210e5'), icon: <IMic /> },
  { to: '/queue', label: tu('s.aec93b16ba'), icon: <IClock /> },
  { to: '/settings', label: tu('s.7f17c7c62a'), icon: <ISettings /> },
  { to: '/about', label: tu('s.b9c9ff652d'), icon: <IBook /> },
];
}


/**
 * Review #12: one menu on every screen. Inside a project, the same app menu plus the project's
 * own section (lines, voices for the scene, timeline).
 */
export function projectNav(projectId: string, projectName?: string): NavItem[] {
  const short = projectName && projectName.length > 22 ? projectName.slice(0, 21) + '…' : projectName;
  return [
    ...appNav(),
    { to: `/project/${projectId}`, label: tu('s.11776859cd'), icon: <IList />, end: true, sub: true, section: short ? tu('t.179e417a91', { p0: short }) : tu('s.00d705b702'), testId: 'nav-project-lines' },
    { to: `/project/${projectId}/voices`, label: tu('s.a4d5419750'), icon: <IUsers />, sub: true, testId: 'nav-project-voices' },
    { to: `/project/${projectId}/timeline`, label: tu('s.623c81e79b'), icon: <IWave />, sub: true, testId: 'nav-project-timeline' },
  ];
}

export function SideNav({ items, footer }: { items: NavItem[]; footer?: ReactNode }) {
  const loc = useLocation();
  return (
    <aside className="sidebar" data-testid="app-sidenav">
      {items.map((it) => {
        const [path, search] = it.to.split('?');
        const active = search
          ? loc.pathname === path && loc.search === `?${search}`
          : loc.pathname === path && (it.end ? loc.search === '' : true);
        return (
          <div key={it.to} style={{ display: 'contents' }}>
            {it.section && <div className="nav-section">{it.section}</div>}
            <NavLink to={it.to} end={it.end} className={'nav-item' + (active ? ' active' : '') + (it.sub ? ' sub' : '')} data-testid={it.testId}>
              {it.icon}
              {it.label}
            </NavLink>
          </div>
        );
      })}
      {footer && <div className="side-foot">{footer}</div>}
    </aside>
  );
}

export function StatusBar({ extra }: { extra?: ReactNode }) {
  const { status, refreshSettings } = useAppState();
  const [unloadMsg, setUnloadMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const available = Boolean(status?.available);
  const gpuLabel = available ? (status?.gpu_name || status?.label || tu('s.fdc64e6ca7')) : (status?.label || status?.gpu_name || tu('s.fdc64e6ca7'));
  const showVram = available && (status?.vram_total_gb ?? 0) > 0;

  async function freeGpu() {
    setBusy(true);
    try {
      const r = await api.unloadGpu();
      if (!r.available) {
        setUnloadMsg(tu('s.fdc64e6ca7'));
      } else {
        const b = r.before.free_gb ?? (r.before.free_mib != null ? r.before.free_mib / 1024 : null);
        const a = r.after.free_gb ?? (r.after.free_mib != null ? r.after.free_mib / 1024 : null);
        setUnloadMsg(
          b != null && a != null
            ? tu('t.236c5bc3a8', { p0: b.toFixed(2), p1: a.toFixed(2) })
            : tu('s.46584cffc2'),
        );
      }
      await refreshSettings();
    } catch (e) {
      setUnloadMsg(e instanceof Error ? e.message : tu('s.fdc64e6ca7'));
    } finally {
      setBusy(false);
    }
  }

  return (
    <footer className="status-bar" data-testid="status-bar">
      <span>
        <span className="dot" />
        {tu('s.4c0f210516')} {status?.offline ? 'offline' : 'online'}
      </span>
      <div className="sp">
        {extra}
        <span data-testid="status-gpu">
          <IGpu size={13} /> <span className="sb-long">GPU: {gpuLabel}{showVram ? ' · ' : ''}</span>
          {showVram ? `${status!.vram_used_gb.toFixed(1)} / ${status!.vram_total_gb.toFixed(1)} GB` : <span className="sb-short">—</span>}
        </span>
        {status?.temperature_c != null && (
          <span data-testid="status-temp">
            <ITemp size={13} /> <span className="sb-long">{tu('s.4646888bc1')}{' '}</span>{status.temperature_c}°C
          </span>
        )}
        <button
          className="btn sm ghost"
          type="button"
          onClick={() => void freeGpu()}
          disabled={busy}
          title={tu('s.0d1a3dff4a')}
          data-testid="gpu-unload"
          aria-label={busy ? tu('s.8734ff3fdd') : tu('s.0b76f655e6')}
        >
          {busy ? tu('s.8734ff3fdd') : <><span className="sb-long">{tu('s.0b76f655e6')}</span><span className="sb-short">{tu('s.1e9ca48665')}</span></>}
        </button>
        {unloadMsg && <span className="muted">{unloadMsg}</span>}
      </div>
    </footer>
  );
}

export function DefaultActions() {
  return (
    <>
      <ThemeToggle />
      <HelpButton />
      <Bell />
    </>
  );
}

export function AppShell({
  children,
  nav = appNav(),
  title,
  search,
  actions,
  footer,
  sideFooter,
  brand,
  dataScreen,
}: {
  children: ReactNode;
  nav?: NavItem[];
  title?: ReactNode;
  search?: ReactNode;
  actions?: ReactNode;
  footer?: ReactNode;
  sideFooter?: ReactNode;
  brand?: ReactNode;
  dataScreen: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className={'shell' + (open ? ' nav-open' : '')} data-screen={dataScreen}>
      <header className="app-header">
        <button className="icon-btn menu-toggle" onClick={() => setOpen((v) => !v)} aria-label={tu('s.dd904bebd6')}>
          <IMenu />
        </button>
        {brand ?? <Brand />}
        {title}
        {search && <div className="header-search">{search}</div>}
        <div className="header-actions">
          {actions ?? <DefaultActions />}
        </div>
      </header>
      <SideNav items={nav} footer={sideFooter} />
      <main>{children}</main>
      {footer ?? <StatusBar />}
    </div>
  );
}

export function HeaderSearch({ placeholder, onSearch, value }: { placeholder: string; onSearch?: (q: string) => void; value?: string }) {
  const inputRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() === 'k' && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        inputRef.current?.focus();
        inputRef.current?.select();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
  return (
    <label className="search" data-testid="header-search">
      <ISearch size={15} />
      <input
        ref={inputRef}
        type="search"
        placeholder={placeholder}
        value={value}
        onChange={(e) => onSearch?.(e.target.value)}
      />
      <span className="kbd">Ctrl+K</span>
    </label>
  );
}

export function IconHint() {
  return <HelpButton />;
}

export function Bell() {
  const nav = useNavigate();
  const [open, setOpen] = useState(false);
  const [jobs, setJobs] = useState<EnrichedJob[]>([]);
  const unread = jobs.filter((j) => ['done', 'partial', 'error', 'cancelled'].includes(mapJobStatus(j.status)) ).length;

  async function reload() {
    try {
      const rows = await listAllJobs();
      const recent = rows
        .filter((j) => ['done', 'partial', 'error', 'cancelled', 'generating', 'running', 'queued'].includes(j.status || ''))
        .slice(0, 8);
      setJobs(recent);
    } catch {
      setJobs([]);
    }
  }

  useEffect(() => {
    void reload();
    let cancel = false;
    let timer: number;
    const tick = async () => {
      try {
        const state = await getQueueState();
        if (cancel) return;
        const ms = jobIsActive(state.active ? 'running' : '') || state.active > 0 || state.queued > 0 ? 2000 : 10000;
        if (!cancel) void reload();
        timer = window.setTimeout(tick, ms);
      } catch {
        timer = window.setTimeout(tick, 10000);
      }
    };
    timer = window.setTimeout(tick, 2000);
    return () => {
      cancel = true;
      window.clearTimeout(timer);
    };
  }, []);

  return (
    <div className="prod-bell" data-testid="notifications">
      <button
        className="icon-btn"
        type="button"
        aria-label={tu('s.ee3c35f311')}
        title={tu('s.ee3c35f311')}
        data-testid="notifications-button"
        onClick={() => { setOpen((v) => !v); if (!open) void reload(); }}
      >
        <IBell />
        {unread > 0 && <span className="prod-bell-dot" />}
      </button>
      {open && (
        <div className="prod-bell-menu" data-testid="notifications-menu">
          <div className="prod-bell-head">
            <b>{tu('s.2ff0834493')}</b>
            <button className="btn sm ghost" type="button" onClick={() => { setOpen(false); nav('/queue'); }}>{tu('s.aec93b16ba')}</button>
          </div>
          {jobs.length === 0 && <div className="muted" style={{ padding: 10 }}>{tu('s.dc51802705')}</div>}
          {jobs.map((j) => (
            <button
              key={j.id}
              type="button"
              className="prod-bell-item"
              onClick={() => { setOpen(false); nav('/queue'); }}
            >
              <span className={'badge ' + (mapJobStatus(j.status) === 'done' ? 'ok' : mapJobStatus(j.status) === 'error' ? '' : 'busy')}>
                {mapJobStatus(j.status) === 'partial' ? tu('s.2c770e3a64') : mapJobStatus(j.status)}
              </span>
              <span>{j.project_name || j.scope || j.id}</span>
              {j.error && <span className="muted" style={{ color: 'var(--red)' }}>{j.error.split('\n')[0]}</span>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
