import { Link, useSearchParams } from 'react-router-dom';
import { APP_NAV, AppShell, EngineSideFooter } from '@/components/Chrome';
import { ISettings, IFolder, IModels, IJournal, IBook, ILogout, IRefresh } from '@/components/Icons';
import { useAppState } from '@/store/AppState';
import XaiTab from '@/pages/settings/XaiTab';
import GeneralTab from '@/pages/settings/GeneralTab';
import ModulesTab from '@/pages/settings/ModulesTab';

const TABS = ['xai', 'general', 'modules'] as const;
type Tab = (typeof TABS)[number];

export default function XaiSettingsPage() {
  const [params, setParams] = useSearchParams();
  const raw = (params.get('tab') || 'xai').toLowerCase();
  const tab: Tab = (TABS as readonly string[]).includes(raw) ? (raw as Tab) : 'xai';
  const { refreshSettings, status } = useAppState();

  // review #12: the same app menu as everywhere, the settings tabs as its own section
  const NAV = [
    ...APP_NAV,
    { to: '/settings?tab=xai', label: 'Настройки xAI', icon: <ISettings />, end: tab === 'xai', sub: true, section: 'Настройки' },
    { to: '/settings?tab=general', label: 'Общие', icon: <IFolder />, sub: true },
    { to: '/settings?tab=modules', label: 'Модули', icon: <IModels />, sub: true },
    { to: '/settings?tab=xai#journal', label: 'Журнал', icon: <IJournal />, sub: true },
  ];

  const titles: Record<Tab, { h: string; d: string }> = {
    xai: { h: 'Настройки xAI', d: 'Управление API ключом, бюджетом и использованием модуля авторазметки' },
    general: { h: 'Общие настройки', d: 'Тема, папка данных и пути к локальным моделям' },
    modules: { h: 'Модули', d: 'Состояние xAI, RUAccent и ffmpeg' },
  };

  return (
    <AppShell
      dataScreen="settings"
      nav={NAV}
      brand={
        <div className="brand">
          <span className="title">LocalPlayTTS</span>
          <span className="sub">xAI</span>
        </div>
      }
      title={
        <div>
          <h1 style={{ fontSize: 20 }}>{titles[tab].h}</h1>
          <div className="muted">{titles[tab].d}</div>
        </div>
      }
      actions={<button className="btn sm" type="button" onClick={() => void refreshSettings()}><IRefresh size={13} /> Обновить статус</button>}
      sideFooter={
        <div>
          <div><span className="dot" /> LocalPlayTTS</div>
          <EngineSideFooter status={status} showVersion />
          <div style={{ marginTop: 12 }}>
            <Link to="/about" className="muted" style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
              <IBook size={13} /> Документация
            </Link>
          </div>
          <div>
            <button className="btn sm ghost" type="button" disabled title="В локальном приложении нет учётки — выход не требуется">
              <ILogout size={13} /> Выйти
            </button>
          </div>
        </div>
      }
    >
      <div className="page markup-settings" data-testid={`settings-tab-${tab}`}>
        <div className="settings-tabs" role="tablist">
          {([
            ['xai', 'xAI'],
            ['general', 'Общие'],
            ['modules', 'Модули'],
          ] as const).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={tab === id}
              className={'tab' + (tab === id ? ' active' : '')}
              onClick={() => setParams(id === 'xai' ? {} : { tab: id })}
            >
              {label}
            </button>
          ))}
          <Link to="/voices" className="tab">Голоса →</Link>
        </div>
        {tab === 'xai' && <XaiTab />}
        {tab === 'general' && <GeneralTab />}
        {tab === 'modules' && <ModulesTab />}
      </div>
    </AppShell>
  );
}
