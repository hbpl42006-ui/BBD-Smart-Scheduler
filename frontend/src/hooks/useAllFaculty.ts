'use client';
import { useEffect, useState } from 'react';
import { fetchAllFaculty } from '@/lib/api/facultyOptions';
import type { FacultyOption } from '@/lib/facultyOptions';

/** The full active faculty list (not page 1 of /faculty/), with loading and error states. */
export function useAllFaculty() {
  const [items, setItems] = useState<FacultyOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let alive = true;
    fetchAllFaculty(attempt > 0)
      .then(rows => { if (alive) { setItems(rows); setError(''); } })
      .catch(() => { if (alive) setError('Unable to load the faculty list.'); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [attempt]);
  return { items, loading, error, retry: () => { setLoading(true); setError(''); setAttempt(n => n + 1); } };
}
