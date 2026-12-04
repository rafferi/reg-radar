import { BrowserRouter, Routes, Route } from 'react-router-dom';
import FeedPage from './pages/FeedPage';
import DetailPage from './pages/DetailPage';
import RegulationsPage from './pages/RegulationsPage';
import { useRegulations } from './hooks/useRegulations';

function App() {
  const regulations = useRegulations();

  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<FeedPage />} />
        <Route path="/publication/:id" element={<DetailPage />} />
        <Route path="/regulations" element={<RegulationsPage regulations={regulations} />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;
