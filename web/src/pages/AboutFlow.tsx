import { Link } from 'react-router-dom';
import { AppShell } from '@/components/Chrome';
import { IHome, IPlus, IUsers, IMic, IDoc, ISpark, ICheck, IClock, IPlay, IGrid, IExport, IRefresh, ISettings } from '@/components/Icons';
import { characterHref, lastProjectId, projectHref } from '@/lib/last-project';
import { t as tu } from '@/i18n';

export default function AboutFlow() {
  const projectId = lastProjectId();
  const steps = [
    { n: 1, title: tu('s.6760a79b03'), d: tu('s.1573cf3b4b'), to: '/', icon: <IHome /> },
    { n: 2, title: tu('s.29bae9d5e5'), d: tu('s.30c197ae0d'), to: '/import', icon: <IPlus /> },
    { n: 3, title: tu('s.52df951c60'), d: tu('s.29df5ac05c'), to: '/import', icon: <IUsers /> },
    { n: 4, title: tu('s.322ca58e9e'), d: tu('s.8e7281d1f4'), to: '/voices', icon: <IMic /> },
    { n: 5, title: tu('s.25b1fca9c2'), d: tu('s.ce587dc953'), to: projectHref(), icon: <IDoc /> },
    { n: '6A', title: tu('s.73d7d1be91'), d: tu('s.4dffeb8fa6'), to: projectHref(), icon: <ISpark /> },
    { n: '6B', title: tu('s.2dffd748f6'), d: tu('s.0d817e606d'), to: projectHref('', 'confirm=1'), icon: <ISpark /> },
    { n: 7, title: tu('s.8000f63afb'), d: tu('s.6b3d75dd8c'), to: projectHref('', 'confirm=1'), icon: <ICheck /> },
    { n: 8, title: 'Diff', d: tu('s.152d932707'), to: projectHref('/diff'), icon: <IDoc /> },
    { n: 9, title: tu('s.371e975ee9'), d: tu('s.685356d098'), to: projectHref('/diff'), icon: <ICheck /> },
    { n: 10, title: tu('s.dffa517cc0'), d: tu('s.329aee7cb8'), to: '/queue', icon: <IClock /> },
    { n: 11, title: tu('s.0f30afc37e'), d: tu('s.ad5fe39d21'), to: projectHref('/preview'), icon: <IPlay /> },
    { n: 12, title: tu('s.089bfee478'), d: tu('s.006d623ba1'), to: projectHref('/timeline'), icon: <IGrid /> },
    { n: 13, title: tu('s.dd5016c829'), d: tu('s.543df19a57'), to: projectHref('/timeline'), icon: <IExport /> },
  ];

  return (
    <AppShell dataScreen="flow" title={<div><h1 style={{ fontSize: 20 }}>LocalPlayTTS</h1><div className="muted">{tu('s.0b9ad338f9')}</div></div>}>
      <div className="flow-page">
        <h2 style={{ marginBottom: 16 }}>{tu('s.6c44cb8a8b')}</h2>
        {!projectId && <p className="muted" style={{ marginBottom: 12 }}>{tu('s.0a8e7439f6')}</p>}
        <div className="flow">
          {steps.map((s) => (
            <Link key={s.n} to={s.to} className="flow-card">
              <div className="n">{s.n}</div>
              <b>{s.title}</b>
              <p className="muted">{s.d}</p>
            </Link>
          ))}
        </div>
        <h2 style={{ margin: '24px 0 12px' }}>{tu('s.b663acd45d')}</h2>
        <div className="flow">
          <Link to={projectHref()} className="flow-card"><IRefresh /> <b>{tu('s.df47f088be')}</b><p className="muted">{tu('s.d5a3fb16ae')}</p></Link>
          <Link to={characterHref()} className="flow-card"><IUsers /> <b>{tu('s.784baed1a8')}</b><p className="muted">{tu('s.c098841fe1')}</p></Link>
          <Link to="/voices" className="flow-card"><IMic /> <b>{tu('s.1b16d651d8')}</b><p className="muted">{tu('s.ffd9bbf4bf')}</p></Link>
          <Link to="/settings" className="flow-card"><ISettings /> <b>{tu('s.4c380bd4ba')}</b><p className="muted">{tu('s.35b8bd9e1e')}</p></Link>
        </div>
      </div>
    </AppShell>
  );
}
