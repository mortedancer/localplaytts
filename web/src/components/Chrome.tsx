import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import type { ReactNode } from 'react';
import { useEffect, useRef, useState } from 'react';
import { api } from '@/api/client';
import { getQueueState, jobIsActive, listAllJobs, mapJobStatus, type EnrichedJob } from '@/api/production';
import { useAppState } from '@/store/AppState';
import type { SystemStatus } from '@/types/models';
import {
  IBell, IFolder, IHelp, IMenu, IMic, IMoon, ISettings, ISun, IClock, IGpu, ITemp,
  LogoMark, LogoMasks, ISearch, IImport, IBook, IList, IUsers, IWave,
} from './Icons';

export function Brand({ wordmark = 'en', masks = false }: { wordmark?: 'ru' | 'en' | 'both'; masks?: boolean }) {
  return (
    <NavLink to="/" className="brand" data-testid="app-brand">
      {masks ? <LogoMasks /> : <LogoMark />}
      <div>
        {wordmark !== 'en' && <div className="title">ПьесаОзвучка</div>}
        {wordmark !== 'ru' && <div className={wordmark === 'both' ? 'sub' : 'title'}>LocalPlayTTS</div>}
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
    lines.push(`Движок: ${parts.join(' · ')}`);
  }
  const gpu = status.gpu_available
    ? (status.gpu_name || status.device || status.gpu_label)
    : (status.gpu_label || status.label || (status.gpu_name ? status.gpu_name : 'нет данных'));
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
          ⚠ Детектор каши: ASR не работает, только эвристики
        </div>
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
    <button className="icon-btn" onClick={toggleTheme} aria-label="Тема" data-testid="theme-toggle" title="Сменить тему">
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
      aria-label="Справка"
      title={here ? 'Справка открыта' : 'Справка'}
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

export const APP_NAV: NavItem[] = [
  { to: '/', label: 'Проекты', icon: <IFolder />, end: true },
  { to: '/import', label: 'Импорт', icon: <IImport /> },
  { to: '/voices', label: 'Голоса', icon: <IMic /> },
  { to: '/queue', label: 'Очередь', icon: <IClock /> },
  { to: '/settings', label: 'Настройки', icon: <ISettings /> },
  { to: '/about', label: 'О приложении', icon: <IBook /> },
];

/**
 * Review #12: one menu on every screen. Inside a project, the same app menu plus the project's
 * own section (lines, voices for the scene, timeline).
 */
export function projectNav(projectId: string, projectName?: string): NavItem[] {
  const short = projectName && projectName.length > 22 ? projectName.slice(0, 21) + '…' : projectName;
  return [
    ...APP_NAV,
    { to: `/project/${projectId}`, label: 'Реплики', icon: <IList />, end: true, sub: true, section: short ? `Пьеса «${short}»` : 'Пьеса', testId: 'nav-project-lines' },
    { to: `/project/${projectId}/voices`, label: 'Голоса для сцены', icon: <IUsers />, sub: true, testId: 'nav-project-voices' },
    { to: `/project/${projectId}/timeline`, label: 'Таймлайн', icon: <IWave />, sub: true, testId: 'nav-project-timeline' },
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
  const gpuLabel = available ? (status?.gpu_name || status?.label || 'нет данных') : (status?.label || status?.gpu_name || 'нет данных');
  const showVram = available && (status?.vram_total_gb ?? 0) > 0;

  async function freeGpu() {
    setBusy(true);
    try {
      const r = await api.unloadGpu();
      if (!r.available) {
        setUnloadMsg('нет данных');
      } else {
        const b = r.before.free_gb ?? (r.before.free_mib != null ? r.before.free_mib / 1024 : null);
        const a = r.after.free_gb ?? (r.after.free_mib != null ? r.after.free_mib / 1024 : null);
        setUnloadMsg(
          b != null && a != null
            ? `До: ${b.toFixed(2)} ГБ свободно → После: ${a.toFixed(2)} ГБ свободно`
            : 'Память GPU освобождена',
        );
      }
      await refreshSettings();
    } catch (e) {
      setUnloadMsg(e instanceof Error ? e.message : 'нет данных');
    } finally {
      setBusy(false);
    }
  }

  return (
    <footer className="status-bar" data-testid="status-bar">
      <span>
        <span className="dot" />
        Локально · {status?.offline ? 'offline' : 'online'}
      </span>
      <div className="sp">
        {extra}
        <span data-testid="status-gpu">
          <IGpu size={13} /> <span className="sb-long">GPU: {gpuLabel}{showVram ? ' · ' : ''}</span>
          {showVram ? `${status!.vram_used_gb.toFixed(1)} / ${status!.vram_total_gb.toFixed(1)} GB` : <span className="sb-short">—</span>}
        </span>
        {status?.temperature_c != null && (
          <span data-testid="status-temp">
            <ITemp size={13} /> <span className="sb-long">Температура: </span>{status.temperature_c}°C
          </span>
        )}
        <button
          className="btn sm ghost"
          type="button"
          onClick={() => void freeGpu()}
          disabled={busy}
          title="Выгрузить модель, gc, empty_cache"
          data-testid="gpu-unload"
          aria-label={busy ? 'Освобождаю…' : 'Освободить память GPU'}
        >
          {busy ? 'Освобождаю…' : <><span className="sb-long">Освободить память GPU</span><span className="sb-short">Выгрузить GPU</span></>}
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
  nav = APP_NAV,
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
        <button className="icon-btn menu-toggle" onClick={() => setOpen((v) => !v)} aria-label="Меню">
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
        aria-label="Уведомления"
        title="Уведомления"
        data-testid="notifications-button"
        onClick={() => { setOpen((v) => !v); if (!open) void reload(); }}
      >
        <IBell />
        {unread > 0 && <span className="prod-bell-dot" />}
      </button>
      {open && (
        <div className="prod-bell-menu" data-testid="notifications-menu">
          <div className="prod-bell-head">
            <b>Задачи</b>
            <button className="btn sm ghost" type="button" onClick={() => { setOpen(false); nav('/queue'); }}>Очередь</button>
          </div>
          {jobs.length === 0 && <div className="muted" style={{ padding: 10 }}>Нет недавних задач</div>}
          {jobs.map((j) => (
            <button
              key={j.id}
              type="button"
              className="prod-bell-item"
              onClick={() => { setOpen(false); nav('/queue'); }}
            >
              <span className={'badge ' + (mapJobStatus(j.status) === 'done' ? 'ok' : mapJobStatus(j.status) === 'error' ? '' : 'busy')}>
                {mapJobStatus(j.status) === 'partial' ? 'частично' : mapJobStatus(j.status)}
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
