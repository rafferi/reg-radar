import { BrowserRouter, Navigate, Routes, Route } from 'react-router-dom';
import ProfilePage from './pages/ProfilePage';
import FeedPage from './pages/FeedPage';
import DetailPage from './pages/DetailPage';
import RegulationsPage from './pages/RegulationsPage';
import MonitoringPage from './pages/MonitoringPage';
import { isDemo } from './utils/apiClient';
import { useRegulations } from './hooks/useRegulations';

function App() {
  const regulations = useRegulations();

  return (
    <BrowserRouter>
      <div className="max-w-5xl mx-auto px-6 pt-4 flex flex-wrap items-center justify-between gap-2">
        <span role="status" className="text-sm font-semibold text-main">{isDemo() ? 'Демо · учебные данные, изменения локальные' : 'Рабочий режим · данные сервера'}</span>
        <button className="glass-button-secondary" onClick={() => {
          sessionStorage.setItem('radar-mode', isDemo() ? 'live' : 'demo');
          window.location.reload();
        }}>{isDemo() ? 'Перейти в рабочий режим' : 'Открыть деморежим'}</button>
      </div>
      <Routes>
        <Route path="/" element={<FeedPage />} />
        <Route path="/publication/:id" element={<DetailPage />} />
        <Route path="/profile" element={isDemo() ? <Navigate to="/" replace /> : <ProfilePage />} />
        <Route path="/monitoring" element={<MonitoringPage />} />
        <Route path="/regulations" element={<RegulationsPage regulations={regulations} />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;
