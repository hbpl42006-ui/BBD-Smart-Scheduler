import { apiClient } from './client';
import type { FacultyOption } from '@/lib/facultyOptions';

let cache: Promise<FacultyOption[]> | null = null;

/** Every active faculty member, one request, cached for the page session. */
export function fetchAllFaculty(force = false): Promise<FacultyOption[]> {
  if (!cache || force) {
    cache = apiClient.get<FacultyOption[]>('/faculty/options/').then(response => response.data);
    cache.catch(() => { cache = null; }); // let the next call retry
  }
  return cache;
}
