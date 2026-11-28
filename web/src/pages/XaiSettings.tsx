import { Link, useSearchParams } from 'react-router-dom';
import { appNav, AppShell, EngineSideFooter } from '@/components/Chrome';
import { ISettings, IFolder, IModels, IJournal, IBook, ILogout, IRefresh } from '@/components/Icons';
import { useAppState } from '@/store/AppState';
import XaiTab from '@/pages/settings/XaiTab';
import GeneralTab from '@/pages/settings/GeneralTab';
import ModulesTab from '@/pages/settings/ModulesTab';
import { t as tu } from '@/i18n';

const TABS = ['xai', 'general', 'modules'] as const;
type Tab = (typeof TABS)[number];

export default function XaiSettingsPage() {
  const [params, setParams] = useSearchParams();
  const raw = (params.get('tab') || 'xai').toLowerCase();
  const tab: Tab = (TABS as readonly string[]).includes(raw) ? (raw as Tab) : 'xai';
  const { refreshSettings, status } = useAppState();

  // review #12: the same app menu as everywhere, the settings tabs as its own section
  const NAV = [
    ...appNav(),
    { to: '/settings?tab=xai', label: tu('s.4c380bd4ba'), icon: <ISettings />, end: tab === 'xai', sub: true, section: tu('s.7f17c7c62a') },
    { to: '/settings?tab=general', label: tu('settings.tab.general'), icon: <IFolder />, sub: true },
    { to: '/settings?tab=modules', label: tu('settings.tab.modules'), icon: <IModels />, sub: true },
    { to: '/settings?tab=xai#journal', label: tu('s.67ade741ae'), icon: <IJournal />, sub: true },
  ];

  const titles: Record<Tab, { h: string; d: string }> = {
    xai: { h: tu('s.4c380bd4ba'), d: tu('s.9bb46378a9') },
    general: { h: tu('settings.general.title'), d: tu('s.8785baa824') },
    modules: { h: tu('settings.tab.modules'), d: tu('s.d20189e300') },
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
      actions={<button className="btn sm" type="button" onClick={() => void refreshSettings()}><IRefresh size={13} /> {tu('s.6cc5dc8358')}</button>}
      sideFooter={
        <div>
          <div><span className="dot" /> LocalPlayTTS</div>
          <EngineSideFooter status={status} showVersion />
          <div style={{ marginTop: 12 }}>
            <Link to="/about" className="muted" style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
              <IBook size={13} /> {tu('s.c53a5edce4')}</Link>
          </div>
          <div>
            <button className="btn sm ghost" type="button" disabled title={tu('s.dd0544e7cd')}>
              <ILogout size={13} /> {tu('s.026abb1e0a')}</button>
          </div>
        </div>
      }
    >
      <div className="page markup-settings" data-testid={`settings-tab-${tab}`}>
        <div className="settings-tabs" role="tablist">
          {([
            ['xai', 'xAI'],
            ['general', tu('settings.tab.general')],
            ['modules', tu('settings.tab.modules')],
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
          <Link to="/voices" className="tab">{tu('s.ef8680b69f')}</Link>
        </div>
        {tab === 'xai' && <XaiTab />}
        {tab === 'general' && <GeneralTab />}
        {tab === 'modules' && <ModulesTab />}
      </div>
    </AppShell>
  );
}
