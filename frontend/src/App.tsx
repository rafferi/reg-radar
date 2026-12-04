import { BrowserRouter, Routes, Route } from 'react-router-dom';
import FeedPage from './pages/FeedPage';
import DetailPage from './pages/DetailPage';
import RegulationsPage from './pages/RegulationsPage';

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<FeedPage />} />
        <Route path="/publication/:id" element={<DetailPage />} />
        <Route path="/regulations" element={<RegulationsPage />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;