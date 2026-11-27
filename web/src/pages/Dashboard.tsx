import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { api } from '@/api/client';
import {
  createDemoProject,
  downloadProjectZip,
  listProjectsRaw,
  renameProject,
  softDeleteProject,
} from '@/api/production';
import type { Project } from '@/types/models';
import { AppShell, HeaderSearch, DefaultActions } from '@/components/Chrome';
import { IPlus, ISearch, IFilter, IGrid, ISpark, IScene, IUsers, ITheater, ISkull, IBird, IMasks, IBook } from '@/components/Icons';
import { formatUsd } from '@/lib/format';
import { formatRuDateTime } from '@/lib/dates';
import { rememberProject } from '@/lib/last-project';

const ICONS = { theater: ITheater, skull: ISkull, bird: IBird, masks: IMasks };

function enrich(raw: Record<string, unknown>, typed: Project): Project {
  const lineCount = Number(raw.line_count ?? 0);
  const ready = Number(raw.lines_ready ?? 0);
  const progress = lineCount > 0 ? Math.round((100 * ready) / lineCount) : 0;
  return {
    ...typed,
    scene_count: Number(raw.scene_count ?? typed.scene_count ?? 0),
    character_count: Number(raw.character_count ?? typed.character_count ?? 0),
    scenes_done: Number(raw.scenes_done ?? ready),
    generation_progress: progress,
    generation_status: progress >= 100 && lineCount > 0 ? 'ready' : ready > 0 ? 'generating' : 'draft',
    xai_cost_total: Number(raw.xai_cost_total ?? typed.xai_cost_total ?? 0),
  };
}

export default function Dashboard() {
  const [params] = useSearchParams();
  const forceEmpty = params.get('empty') === '1';
  const [projects, setProjects] = useState<Project[]>([]);
  const [q, setQ] = useState('');
  const [filter, setFilter] = useState<'all' | 'recent' | 'xai'>('all');
  const [menuId, setMenuId] = useState<string | null>(null);
  const [rename, setRename] = useState<{ id: string; name: string } | null>(null);
  const [confirmDel, setConfirmDel] = useState<Project | null>(null);
  const nav = useNavigate();

  async function reload() {
    const [typed, raw] = await Promise.all([api.listProjects(), listProjectsRaw().catch(() => [])]);
    const byId = new Map(raw.map((r) => [String(r.id), r]));
    setProjects(typed.map((p) => enrich(byId.get(p.id) ?? {}, p)));
  }
  useEffect(() => { void reload(); }, []);

  const visible = useMemo(() => {
    if (forceEmpty) return [];
    let rows = projects;
    if (q.trim()) {
      const s = q.trim().toLowerCase();
      rows = rows.filter((p) => p.name.toLowerCase().includes(s));
    }
    if (filter === 'xai') rows = rows.filter((p) => p.xai_cost_total > 0);
    if (filter === 'recent') rows = [...rows].sort((a, b) => b.updated_at.localeCompare(a.updated_at));
    return rows;
  }, [projects, q, filter, forceEmpty]);

  const isEmpty = visible.length === 0 && !q && filter === 'all';

  async function openDemo() {
    const p = await createDemoProject();
    rememberProject(p.id);
    nav(`/project/${p.id}`);
  }

  const shell = (body: ReactNode, screen: string) => (
    <AppShell
      dataScreen={screen}
      search={<HeaderSearch placeholder="Поиск по проектам..." value={q} onSearch={setQ} />}
      actions={<DefaultActions />}
    >
      {body}
    </AppShell>
  );

  if (isEmpty) {
    return shell(
      <div className="page" data-testid="dashboard-empty">
        <div className="empty-hero">
          <h1>Пока нет проектов</h1>
          <p className="lead">Импортируйте пьесу или создайте с нуля.<br /><em>Всё работает локально.</em></p>
          <div className="empty-actions">
            <button className="btn primary lg" type="button" data-testid="new-project" onClick={() => nav('/import')}><IPlus /> Новый проект</button>
            <button className="btn lg" type="button" data-testid="open-demo" onClick={() => void openDemo()}><IBook /> Открыть пример «Вишнёвый сад»</button>
          </div>
        </div>
      </div>,
      'dashboard-empty',
    );
  }

  return shell(
    <div className="page" data-testid="dashboard">
      <div className="page-head">
        <h1>Проекты</h1>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button className="btn" type="button" data-testid="open-demo" onClick={() => void openDemo()}><IBook /> Пример «Вишнёвый сад»</button>
          <button className="btn primary" type="button" data-testid="new-project" onClick={() => nav('/import')}><IPlus /> Новый проект</button>
        </div>
      </div>
      <div className="toolbar">
        <label className="search">
          <ISearch size={15} />
          <input placeholder="Поиск проектов..." value={q} onChange={(e) => setQ(e.target.value)} data-testid="dashboard-search" />
        </label>
        <div className="seg">
          <button className={'chip' + (filter === 'all' ? ' active' : '')} type="button" data-testid="filter-all" onClick={() => setFilter('all')}><IFilter size={14} /> Все</button>
          <button className={'chip' + (filter === 'recent' ? ' active' : '')} type="button" data-testid="filter-recent" onClick={() => setFilter('recent')}><IGrid size={14} /> Недавние</button>
          <button className={'chip' + (filter === 'xai' ? ' active' : '')} type="button" data-testid="filter-xai" onClick={() => setFilter('xai')}><ISpark size={14} /> С xAI</button>
        </div>
      </div>
      <div className="project-grid">
        {visible.map((p) => {
          const Icon = ICONS[p.icon] || IMasks;
          const busy = p.generation_status === 'generating';
          return (
            <article key={p.id} className="project-card" onClick={() => { rememberProject(p.id); nav(`/project/${p.id}`); }} role="link" tabIndex={0} data-testid={`project-card-${p.id}`}>
              <div className="card-top">
                <div className="card-ico"><Icon size={18} /></div>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div className="name">{p.name}</div>
                  <div className="when">Изменён: {formatRuDateTime(p.updated_at)}</div>
                </div>
                <button className="icon-btn" type="button" onClick={(e) => { e.stopPropagation(); setMenuId(menuId === p.id ? null : p.id); }} aria-label="Ещё" data-testid={`project-menu-${p.id}`}>⋯</button>
                {menuId === p.id && (
                  <div className="prod-card-menu" data-testid={`project-menu-list-${p.id}`} onClick={(e) => e.stopPropagation()}>
                    <button type="button" onClick={() => { rememberProject(p.id); nav(`/project/${p.id}`); }}>Открыть</button>
                    <button type="button" onClick={() => { setRename({ id: p.id, name: p.name }); setMenuId(null); }}>Переименовать</button>
                    <button type="button" onClick={() => { void downloadProjectZip(p.id); setMenuId(null); }}>Экспорт</button>
                    <button type="button" data-action="delete-project" onClick={() => { setConfirmDel(p); setMenuId(null); }}>Удалить в корзину</button>
                  </div>
                )}
              </div>
              <div className="card-meta">
                <span><IScene size={13} /> {p.scene_count} сцен</span>
                <span><IUsers size={13} /> {p.character_count} персонажей</span>
              </div>
              <div className="gen-block">
                <div className="lbl">Озвучка</div>
                <span className={'badge ' + (busy ? 'busy' : p.generation_progress >= 100 ? 'ok' : '')}>
                  {busy ? 'В работе' : p.generation_progress >= 100 ? 'Готово' : 'Черновик'}
                </span>
                <div className={'progress ' + (busy ? 'busy' : '')} style={{ marginTop: 8 }}>
                  <i style={{ width: `${p.generation_progress}%` }} />
                </div>
                <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
                  {p.generation_progress}%
                  <span style={{ float: 'right' }}><ISpark size={13} /> {formatUsd(p.xai_cost_total)}</span>
                </div>
              </div>
            </article>
          );
        })}
        <button className="create-card" type="button" onClick={() => nav('/import')} data-testid="create-card">
          <IPlus size={22} /> Создать
        </button>
      </div>
      {rename && (
        <div className="prod-dialog" data-testid="rename-dialog">
          <div className="box">
            <h3>Переименовать проект</h3>
            <input className="field" value={rename.name} onChange={(e) => setRename({ ...rename, name: e.target.value })} data-testid="rename-input" />
            <div className="row">
              <button className="btn" type="button" onClick={() => setRename(null)}>Отмена</button>
              <button className="btn primary" type="button" data-testid="rename-save" onClick={() => void renameProject(rename.id, rename.name).then(() => { setRename(null); return reload(); })}>Сохранить</button>
            </div>
          </div>
        </div>
      )}
      {confirmDel && (
        <div className="prod-dialog" data-testid="delete-dialog">
          <div className="box">
            <h3>Удалить «{confirmDel.name}» в корзину?</h3>
            <p className="muted">Проект будет скрыт (мягкое удаление). Файлы можно восстановить позже.</p>
            <div className="row">
              <button className="btn" type="button" onClick={() => setConfirmDel(null)}>Отмена</button>
              <button className="btn danger" type="button" data-testid="delete-confirm" data-action="delete-project-confirm" onClick={() => void softDeleteProject(confirmDel.id).then(() => { setConfirmDel(null); return reload(); })}>Удалить</button>
            </div>
          </div>
        </div>
      )}
    </div>,
    'dashboard',
  );
}
