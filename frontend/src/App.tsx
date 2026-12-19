import { useEffect } from 'react';
import { BrowserRouter, Routes, Route, NavLink, Navigate, useLocation } from 'react-router-dom';
import { Radar, LayoutList, BookOpen, Settings2, ArrowLeftRight, Building2 } from 'lucide-react';
import FeedPage from './pages/FeedPage';
import DetailPage from './pages/DetailPage';
import RegulationsPage from './pages/RegulationsPage';
import MonitoringPage from './pages/MonitoringPage';
import ProfilePage from './pages/ProfilePage';
import { isDemo } from './utils/apiClient';
import { useRegulations } from './hooks/useRegulations';

function Workspace() {
  const regulations = useRegulations();
  const { pathname, search } = useLocation();
  useEffect(() => {
    if (!search) window.scrollTo({ top: 0 });
  }, [pathname, search]);
  const demo = isDemo();
  const document = pathname.startsWith('/publication/');
  return (
    <div className="workspace">
      <aside className="sidebar">
        <NavLink to="/" className="brand" aria-label="Регуляторный радар — лента">
          <div className="brand-mark"><Radar size={24} strokeWidth={1.5}/></div>
          <span>Регуляторный радар</span>
        </NavLink>
        <nav aria-label="Основная навигация" className="side-nav">
          <span className="nav-label">Рабочая область</span>
          <NavLink to="/" end className={({isActive}) => 'nav-link' + (isActive || document ? ' selected' : '')}><LayoutList/>Публикации</NavLink>
          <NavLink to="/regulations" className={({isActive}) => 'nav-link' + (isActive ? ' selected' : '')}><BookOpen/>Регламенты</NavLink>
          {!demo && <NavLink to="/profile" className={({isActive}) => 'nav-link' + (isActive ? ' selected' : '')}><Building2/>Профиль компании</NavLink>}
          <NavLink to="/monitoring" className={({isActive}) => 'nav-link' + (isActive ? ' selected' : '')}><Settings2/>Настройки и уведомления</NavLink>
        </nav>
        <div className="sidebar-footer">
          <div className="mode-label" role="status"><span className={'mode-dot' + (demo ? ' demo' : '')}/>{demo ? 'Деморежим' : 'Рабочий режим'}</div>
          <p>{demo ? 'Учебные данные, изменения локальные' : 'Данные сервера'}</p>
          <button className="glass-button-secondary" onClick={() => {
            sessionStorage.setItem('radar-mode', isDemo() ? 'live' : 'demo');
            window.location.reload();
          }}><ArrowLeftRight size={16}/>{demo ? 'Рабочий режим' : 'Открыть деморежим'}</button>
        </div>
      </aside>
      <div className="workspace-main">
        <div className="topbar"><span>Регуляторный мониторинг</span><span className="topbar-divider">/</span><span className="topbar-current">{document ? 'Карточка публикации' : pathname === '/regulations' ? 'Регламенты' : pathname === '/profile' ? 'Профиль компании' : pathname === '/monitoring' ? 'Настройки' : 'Публикации'}</span></div>
        <Routes>
          <Route path="/" element={<FeedPage />} />
          <Route path="/publication/:id" element={<DetailPage />} />
          <Route path="/profile" element={demo ? <Navigate to="/" replace/> : <ProfilePage/>} />
          <Route path="/monitoring" element={<MonitoringPage />} />
          <Route path="/regulations" element={<RegulationsPage regulations={regulations} />} />
        </Routes>
      </div>
    </div>
  );
}

function App() { return <BrowserRouter><Workspace/></BrowserRouter>; }
export default App;
