import { Link } from 'react-router-dom';
import { AppShell } from '@/components/Chrome';
import { IHome, IPlus, IUsers, IMic, IDoc, ISpark, ICheck, IClock, IPlay, IGrid, IExport, IRefresh, ISettings } from '@/components/Icons';
import { characterHref, lastProjectId, projectHref } from '@/lib/last-project';

export default function AboutFlow() {
  const projectId = lastProjectId();
  const steps = [
    { n: 1, title: 'Дашборд', d: 'Обзор проектов, создание нового, импорт пьесы', to: '/', icon: <IHome /> },
    { n: 2, title: 'Создать/Импорт', d: 'Создание пьесы или импорт из файла', to: '/import', icon: <IPlus /> },
    { n: 3, title: 'Разбор персонажей', d: 'Автоматический разбор действующих лиц и реплик', to: '/import', icon: <IUsers /> },
    { n: 4, title: 'Назначение голосов', d: 'Назначение голосов персонажам из библиотеки или кастомных', to: '/voices', icon: <IMic /> },
    { n: 5, title: 'Редактор пьесы', d: 'Просмотр и редактирование текста пьесы, структура сцен и реплик', to: projectHref(), icon: <IDoc /> },
    { n: '6A', title: 'Локальная разметка ударений', d: 'Ручная разметка ударений и пауз в репликах', to: projectHref(), icon: <ISpark /> },
    { n: '6B', title: 'Авторазметка xAI', d: 'Автоматическая разметка ударений и пауз через xAI', to: projectHref('', 'confirm=1'), icon: <ISpark /> },
    { n: 7, title: 'Подтверждение стоимости', d: 'Расчёт ориентировочной стоимости генерации', to: projectHref('', 'confirm=1'), icon: <ICheck /> },
    { n: 8, title: 'Diff', d: 'Сравнение изменений и просмотр различий разметки и озвучки', to: projectHref('/diff'), icon: <IDoc /> },
    { n: 9, title: 'Принятие', d: 'Подтверждение разметки и редактирование и принятие результата', to: projectHref('/diff'), icon: <ICheck /> },
    { n: 10, title: 'Очередь генерации', d: 'Постановка в очередь на генерацию аудио', to: '/queue', icon: <IClock /> },
    { n: 11, title: 'Редактор (плеер реплик)', d: 'Прослушивание и редактирование озвученных реплик', to: projectHref('/preview'), icon: <IPlay /> },
    { n: 12, title: 'Таймлайн микшер', d: 'Микширование и редактирование уровней, эффектов, переходов и тишины', to: projectHref('/timeline'), icon: <IGrid /> },
    { n: 13, title: 'Экспорт', d: 'Экспорт аудио в выбранном формате и настройках', to: projectHref('/timeline'), icon: <IExport /> },
  ];

  return (
    <AppShell dataScreen="flow" title={<div><h1 style={{ fontSize: 20 }}>LocalPlayTTS</h1><div className="muted">User Flow · Процесс работы с приложением · Desktop 16:9 · Dark Theme</div></div>}>
      <div className="flow-page">
        <h2 style={{ marginBottom: 16 }}>Основной поток</h2>
        {!projectId && <p className="muted" style={{ marginBottom: 12 }}>Проект ещё не открыт — ссылки на редактор ведут на дашборд.</p>}
        <div className="flow">
          {steps.map((s) => (
            <Link key={s.n} to={s.to} className="flow-card">
              <div className="n">{s.n}</div>
              <b>{s.title}</b>
              <p className="muted">{s.d}</p>
            </Link>
          ))}
        </div>
        <h2 style={{ margin: '24px 0 12px' }}>Дополнительные переходы</h2>
        <div className="flow">
          <Link to={projectHref()} className="flow-card"><IRefresh /> <b>Пересборка реплики</b><p className="muted">Повторная генерация выбранной реплики</p></Link>
          <Link to={characterHref()} className="flow-card"><IUsers /> <b>Профиль персонажа</b><p className="muted">Редактирование описания, эмоций и настроек персонажа</p></Link>
          <Link to="/voices" className="flow-card"><IMic /> <b>Библиотека голосов</b><p className="muted">Просмотр, прослушивание и управление голосами</p></Link>
          <Link to="/settings" className="flow-card"><ISettings /> <b>Настройки xAI</b><p className="muted">Параметры модели, API, поведение авторазметки</p></Link>
        </div>
      </div>
    </AppShell>
  );
}
