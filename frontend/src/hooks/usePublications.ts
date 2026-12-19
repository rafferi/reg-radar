import { useEffect, useState } from 'react';
import { api, errorText, isDemo } from '../utils/apiClient';
import type { Publication, SourceStatus } from '../types/api';
import { mockPublications, mockSources } from '../data/mockData';

export function usePublications() {
  const demo = isDemo();
  const [publications, setPublications] = useState<Publication[]>(demo ? mockPublications : []);
  const [sources, setSources] = useState<SourceStatus[]>(demo ? mockSources : []);
  const [loading, setLoading] = useState(!demo);
  const [error, setError] = useState('');
  const [sourceError, setSourceError] = useState('');
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (demo) return;
    let alive = true;
    let busy = false;
    const refresh = async () => {
      if (busy) return;
      busy = true;
      await Promise.all([
        api.publications().then(data => { if (alive) { setPublications(data); setError(''); } })
          .catch(e => { if (alive) setError(errorText(e)); }).finally(() => { if (alive) setLoading(false); }),
        api.sources().then(data => { if (alive) { setSources(data); setSourceError(''); } })
          .catch(e => { if (alive) setSourceError(errorText(e)); }),
      ]);
      busy = false;
    };
    void refresh();
    const timer = setInterval(refresh, 15000);
    return () => { alive = false; clearInterval(timer); };
  }, [demo, revision]);
  return { publications, sources, loading, error, sourceError, refresh: () => setRevision(v => v + 1) };
}

export function usePublication(id?: string, revision?: string, version?: string) {
  const demo = isDemo();
  const [reload, setReload] = useState(0);
  const [publication, setPublication] = useState<Publication>();
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(!demo);
  useEffect(() => {
    if (demo || !id) return;
    let alive = true;
    let busy = false;
    setPublication(undefined); setLoading(true); setError('');
    const refresh = async () => {
      if (busy) return;
      busy = true;
      try { const result = await api.publication(id, revision, version); if (alive) { setPublication(result); setError(''); } }
      catch (e) { if (alive) setError(errorText(e)); }
      finally { busy = false; if (alive) setLoading(false); }
    };
    void refresh();
    const timer = setInterval(refresh, 15000);
    return () => { alive = false; clearInterval(timer); };
  }, [id, demo, revision, version, reload]);
  return { refresh: () => setReload(v => v + 1), publication: demo ? mockPublications.find(p => p.id === id) : publication?.id === id ? publication : undefined, loading, error };
}
