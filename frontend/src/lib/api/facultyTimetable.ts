import { apiClient } from './client';

export type SheetItem = { marker: string; detail: string; section: string; room: string; code: string; subject: string; type: string; periods: number };
export type SheetCell = { slot_index: number; span: number; kind: 'break' | 'class' | 'empty'; letter?: string; items: SheetItem[] };
export type FacultyPage = {
  headings: string[];
  faculty: { id: string; name: string; employee_code: string; department: string };
  slots: { id: string; is_break: boolean; short: string; full: string }[];
  rows: { day: string; day_full: string; free: boolean; cells: SheetCell[] }[];
  totals: { total: string; theory: string; practical: string; free_days: string[] };
  subjects: { code: string; name: string; kind: string; hours: string; sections: string }[];
  has_classes: boolean;
  signoff: { heads: { name: string; title: string }[]; dean: { name: string; title: string } };
  footer: string; version: string | null;
  colors: { yellow: string; grey: string };
};
export type FacultyPageResponse = { page: FacultyPage; version: { id: string; version_no: number; status: string; label: string; is_live: boolean } };
export type Source = 'live' | 'draft';

const base = (facultyId: string | 'me') => `/faculty-timetable-page/${facultyId}/`;
export const fetchFacultyPage = (facultyId: string | 'me', source: Source) =>
  apiClient.get<FacultyPageResponse>(base(facultyId), { params: { source } }).then(r => r.data);
export const fetchFacultyPdf = (facultyId: string | 'me', source: Source) =>
  apiClient.get<Blob>(`${base(facultyId)}pdf/`, { params: { source }, responseType: 'blob' });
