import { BrowserRouter, Routes, Route } from 'react-router-dom';
import FeedPage from './pages/FeedPage';
import DetailPage from './pages/DetailPage';
import RegulationsPage from './pages/RegulationsPage';
import MonitoringPage from './pages/MonitoringPage';
import { isDemo } from './utils/apiClient';
import { useRegulations } from './hooks/useRegulations';
import NotificationBell from './components/NotificationBell';

function App() {
  const regulations = useRegulations();

  return (
    <BrowserRouter>
      <div className="max-w-5xl mx-auto px-6 pt-4 flex flex-wrap items-center justify-between gap-2">
        <span role="status" className="text-sm font-semibold text-main">{isDemo() ? 'Демо · учебные данные, изменения локальные' : 'Рабочий режим · данные сервера'}</span>
        <div className="flex items-center gap-2">
          <NotificationBell />
          <button className="glass-button-secondary" onClick={() => {
            sessionStorage.setItem('radar-mode', isDemo() ? 'live' : 'demo');
            window.location.reload();
          }}>{isDemo() ? 'Перейти в рабочий режим' : 'Открыть деморежим'}</button>
        </div>
      </div>
      <Routes>
        <Route path="/" element={<FeedPage />} />
        <Route path="/publication/:id" element={<DetailPage />} />
        <Route path="/monitoring" element={<MonitoringPage />} />
        <Route path="/regulations" element={<RegulationsPage regulations={regulations} />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;
