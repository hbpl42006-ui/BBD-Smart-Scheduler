// Shapes returned by the existing Django API (see API_NOTES.md).
export type Slot = { id: string; is_break: boolean; short: string; full: string; start?: string; end?: string };
export type Item = { marker: string; detail: string; section: string; room: string; code: string; subject: string; type: 'Theory' | 'Practical'; periods: number };
export type Cell = { slot_index: number; span: number; kind: 'break' | 'class' | 'empty'; letter?: string; items: Item[] };
export type Row = { day: string; day_full: string; free: boolean; cells: Cell[] };
export type Subject = { code: string; name: string; kind: 'Theory' | 'Practical'; hours: string | number; sections: string };
export type Page = {
  headings: string[];
  faculty: { id: string; name: string; employee_code: string; department: string };
  slots: Slot[]; rows: Row[];
  totals: { total: string; theory: string; practical: string; free_days: string[] };
  subjects: Subject[]; has_classes: boolean; version: string;
};
export type PageResponse = { page: Page; version: { id: string; version_no: number; status: string; label: string; is_live: boolean; published_at?: string | null } };

export type When = { time: string; start: string; end: string; room: string };
export type TemporaryChange = {
  date: string; day: string; section: string; course_code: string; course_name: string;
  kind: 'cancelled' | 'new'; cancelled: boolean; original: When | null; new: When | null; reason: string;
};
export type TemporaryPlan = { id: string; title: string; event_type: string; start_date: string; end_date: string; changes: TemporaryChange[] };
export type TemporaryResponse = { today: string; version: { id: string; label: string }; plans: TemporaryPlan[] };
