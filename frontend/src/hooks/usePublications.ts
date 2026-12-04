import { useState } from 'react';
import type { Publication, SourceStatus } from '../types/api';
import { mockPublications, mockSources } from '../data/mockData';

export function usePublications() {
  const [publications] = useState<Publication[]>(mockPublications);
  const [sources] = useState<SourceStatus[]>(mockSources);
  const [loading] = useState(false);

  const getPublication = (id: string): Publication | undefined =>
    publications.find(p => p.id === id);

  return { publications, sources, loading, getPublication };
}