// Timetable change notices as the app shows them: the Updates list and the "What changed" sheet.
// Plain TypeScript (no React) so it can be unit tested.

export type ChangeSlot = {
  day_name: string; day_short: string; time: string; short_time: string; room: string; section: string;
  course_code: string; course_short: string; course_name: string; class_type: string;
};
export type ChangeType = 'ADDED' | 'REMOVED' | 'MOVED' | 'ROOM' | 'SECTION' | 'SUBJECT';
export type TimetableChange = { type: ChangeType; summary: string; old: ChangeSlot | null; new: ChangeSlot | null; room_changed?: boolean };
export type UpdateItem = {
  id: string; event_type: 'TIMETABLE_UPDATED' | 'TIMETABLE_PUBLISHED' | string; title: string; message: string; is_read: boolean; created_at: string;
  metadata: { version?: number; previous_version?: number | null; changes?: TimetableChange[] };
};
export type UpdatesPage = { results: UpdateItem[]; count: number; page: number; page_size: number };

const LABELS: Record<ChangeType, string> = {
  ADDED: 'New class', REMOVED: 'Class removed', MOVED: 'Moved', ROOM: 'Room changed', SECTION: 'Section changed', SUBJECT: 'Subject changed',
};

export function changeLabel(change: TimetableChange) {
  const label = LABELS[change.type] ?? change.type;
  return change.type === 'MOVED' && change.room_changed ? `${label}, new room` : label;
}

/** "Mon 9:00 AM - 10:00 AM, DC CS-4L, room 405" */
export function slotLine(slot: ChangeSlot | null) {
  if (!slot) return 'Nothing';
  return `${slot.day_short} ${slot.time}, ${slot.course_short} ${slot.section}, room ${slot.room}`;
}

/** The changes of an update; a first publish lists the classes (as new) but is not a change notice. */
export function changesOf(item: UpdateItem): TimetableChange[] {
  return item.event_type === 'TIMETABLE_UPDATED' ? item.metadata.changes ?? [] : [];
}

/** The second line of a row in the Updates list. */
export function updateSubtitle(item: UpdateItem) {
  const version = item.metadata.version ? `Version ${item.metadata.version}` : 'New version';
  if (item.event_type !== 'TIMETABLE_UPDATED') return `${version} published`;
  const count = changesOf(item).length;
  return `${version}, ${count} change${count === 1 ? '' : 's'}`;
}

/** Spoken by screen readers for one change: "Moved. Was Fri 9:00 AM ... Now Mon 2:00 PM ..." */
export function changeAccessibilityLabel(change: TimetableChange) {
  return `${changeLabel(change)}. Was ${slotLine(change.old)}. Now ${slotLine(change.new)}.`;
}
