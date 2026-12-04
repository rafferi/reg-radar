import { BrowserRouter, Routes, Route } from 'react-router-dom';
import { useEffect, useState } from 'react';
import FeedPage from './pages/FeedPage';
import DetailPage from './pages/DetailPage';
import RegulationsPage from './pages/RegulationsPage';
import { useRegulations } from './hooks/useRegulations';
import type { Publication, RegulationVersion } from './types/api';

interface SavedScenario {
  publications: Publication[];
  regulations: RegulationVersion[];
}

function Radar({ scenario }: { scenario?: SavedScenario }) {
  const regulations = useRegulations(scenario?.regulations);

  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<FeedPage savedPublications={scenario?.publications} />} />
        <Route path="/publication/:id" element={<DetailPage savedPublications={scenario?.publications} />} />
        <Route path="/regulations" element={<RegulationsPage regulations={regulations} />} />
      </Routes>
    </BrowserRouter>
  );
}

function SavedScenarioApp() {
  const [scenario, setScenario] = useState<SavedScenario>();
  const [error, setError] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/saved-scenario', { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error('Не удалось получить сохранённый сценарий.');
        return response.json();
      })
      .then((data: SavedScenario) => setScenario(data))
      .catch(() => {
        if (!controller.signal.aborted) setError(true);
      });
    return () => controller.abort();
  }, []);

  if (error) {
    return (
      <main className="mx-auto max-w-4xl px-6 py-8" role="alert">
        Не удалось загрузить сохранённый сценарий. Запустите локальный сервер из папки демо и обновите страницу.
      </main>
    );
  }
  if (!scenario) return <p className="p-6" role="status">Загружаем сохранённый сценарий…</p>;
  return <Radar scenario={scenario} />;
}

function App() {
  return import.meta.env.VITE_SAVED_SCENARIO === '1' ? <SavedScenarioApp /> : <Radar />;
}

export default App;
