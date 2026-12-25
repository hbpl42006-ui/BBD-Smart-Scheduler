// Which class reminders this phone should show, worked out from the cached timetable (works offline).
// Pure functions only, so they are unit tested. The same rules as the server job (backend/push/reminders.py):
// published temporary changes applied, cancelled classes and LIB skipped, combined sections in one reminder,
// a two period practical once, nothing on quiet days, and nothing for a class that has already started.
import type { Page, TemporaryPlan } from '@/api/types';
import { applyTemporary, classesForDay, isoDate, toMinutes, type ClassItem } from './schedule';
import { formatTime } from './time';
import type { RoomType, VoiceInput } from './voice';

export type ReminderSound = 'default' | 'chime' | 'bell' | 'soft';
export const REMINDER_SOUNDS: { value: ReminderSound; label: string; file?: string }[] = [
  { value: 'default', label: 'Phone' },
  { value: 'chime', label: 'Chime', file: 'chime.wav' },
  { value: 'bell', label: 'Bell', file: 'bell.wav' },
  { value: 'soft', label: 'Soft', file: 'soft.wav' },
];

/** Android channels cannot change sound after they are made, so each sound has its own versioned channel. */
export const reminderChannel = (sound: ReminderSound) => `class-reminders-${sound}-v1`;
export const TIMETABLE_CHANNEL = 'timetable-updates-v1';

export type PlannedReminder = {
  id: string;            // class-2026-12-28-0900: the same id for the phone's own reminder and a server push, so one replaces the other
  fireAt: Date;
  date: string;          // 2026-12-28
  title: string;         // Class at 9:00 AM
  body: string;          // CSAI-2A | Operating Systems | Room 406
  data: Record<string, string>;
  voice: VoiceInput;
};

export const reminderId = (date: string, time24: string) => `class-${date}-${time24.replace(':', '').slice(0, 4)}`;

const roomType = (item: ClassItem): RoomType => (item.online ? 'online' : item.labRoom ? 'lab' : 'classroom');

function roomText(item: ClassItem) {
  if (item.online) return 'Online';
  const rooms = item.rooms.filter(Boolean);
  if (!rooms.length) return 'Room pending';
  return item.labRoom ? rooms.join(', ') : `Room ${rooms.join(', ')}`;
}

/** Classes starting at the same time (a combined class) become one reminder. */
function groupByStart(classes: ClassItem[]) {
  const groups = new Map<string, ClassItem[]>();
  for (const item of classes) groups.set(item.start, [...(groups.get(item.start) ?? []), item]);
  return [...groups.entries()].sort(([a], [b]) => toMinutes(a) - toMinutes(b));
}

export function reminderFor(items: ClassItem[], date: string, facultyName: string): Omit<PlannedReminder, 'fireAt'> {
  const first = items[0];
  const sections = [...new Set(items.flatMap(item => item.sections))].sort();
  const course = [...new Set(items.map(item => item.subject.trim()).filter(Boolean))].join(' / ');
  const isLabBlock = items.some(item => item.type === 'Practical' && item.periods > 1);
  const title = `Class at ${formatTime(first.start)}`;
  const body = [sections.join(', '), course, roomText(first)].filter(Boolean).join(' | ');
  const room = first.online ? '' : first.rooms.filter(Boolean).join(', ');
  return {
    id: reminderId(date, first.start), date, title, body,
    data: {
      type: 'class_reminder', source: 'phone', date, time_24h: first.start, end_24h: first.end, sections: sections.join(', '),
      section_list: JSON.stringify(sections), course_code: first.code, course_name: course, room, room_type: roomType(first),
      is_lab_block: String(isLabBlock), faculty_name: facultyName, title, body,
    },
    voice: { facultyName, time24: first.start, sections, courseName: course, room, roomType: roomType(first), isLabBlock },
  };
}

export type PlanOptions = { leadMinutes: number; quietDays: number[]; days?: number; facultyName: string };

/** JS weekday (Sunday 0) to the server's (Monday 0). */
export const serverWeekday = (date: Date) => (date.getDay() + 6) % 7;

/** Reminders to schedule from `now` for the next `days` days (7 by default), oldest first. */
export function planReminders(page: Page | undefined, plans: TemporaryPlan[] | undefined, now: Date, options: PlanOptions): PlannedReminder[] {
  if (!page) return [];
  const out: PlannedReminder[] = [];
  for (let offset = 0; offset < (options.days ?? 7); offset += 1) {
    const day = new Date(now.getFullYear(), now.getMonth(), now.getDate() + offset);
    const weekday = serverWeekday(day);
    if (weekday > 4 || options.quietDays.includes(weekday)) continue; // the timetable has Monday to Friday only
    const date = isoDate(day);
    const classes = applyTemporary(classesForDay(page, weekday), plans, date, weekday)
      .filter(item => !item.cancelledBy && item.code.toUpperCase() !== 'LIB');
    for (const [start, items] of groupByStart(classes)) {
      const [hour, minute] = start.split(':').map(Number);
      const startsAt = new Date(day.getFullYear(), day.getMonth(), day.getDate(), hour, minute || 0);
      if (startsAt <= now) continue;
      const fireAt = new Date(startsAt.getTime() - options.leadMinutes * 60_000);
      out.push({ ...reminderFor(items, date, options.facultyName), fireAt: fireAt > now ? fireAt : new Date(now.getTime() + 2000) });
    }
  }
  return out;
}

/** Reads the fields of a class reminder from a push or notification payload, whatever layer they arrive in. */
export function reminderData(payload: unknown): Record<string, string> | null {
  const seen = new Set<unknown>();
  const visit = (value: unknown): Record<string, string> | null => {
    if (!value || seen.has(value)) return null;
    if (typeof value === 'string') {
      if (!value.trim().startsWith('{')) return null;
      try { return visit(JSON.parse(value)); } catch { return null; }
    }
    if (typeof value !== 'object') return null;
    seen.add(value);
    const record = value as Record<string, unknown>;
    if (typeof record.type === 'string' && typeof record.time_24h === 'string') {
      return Object.fromEntries(Object.entries(record).map(([k, v]) => [k, typeof v === 'string' ? v : JSON.stringify(v)]));
    }
    for (const key of ['data', 'dataString', 'body', 'notification', 'request', 'content', 'trigger', 'remoteMessage', 'payload']) {
      const found = visit(record[key]);
      if (found) return found;
    }
    return null;
  };
  return visit(payload);
}

/** VoiceInput from reminder data (server push or the phone's own reminder). */
export function voiceFromData(data: Record<string, string>, facultyName?: string): VoiceInput {
  let sections: string[] = [];
  try { sections = JSON.parse(data.section_list ?? '[]'); } catch { sections = (data.sections ?? '').split(',').map(s => s.trim()).filter(Boolean); }
  return {
    facultyName: facultyName || data.faculty_name, time24: data.time_24h, sections, courseName: data.course_name ?? '',
    room: data.room, roomType: (data.room_type as RoomType) || 'classroom', isLabBlock: data.is_lab_block === 'true',
  };
}

/** Where a tapped notification opens. */
export function routeFor(data: Record<string, unknown> | null | undefined): string {
  const type = data?.type;
  if (type === 'class_reminder' && typeof data?.date === 'string') {
    const day = new Date(`${data.date}T00:00:00`);
    const weekday = serverWeekday(day);
    return weekday <= 4 ? `/week?day=${weekday}` : '/';
  }
  if (type === 'temporary_plan') return '/week';
  if (type === 'timetable_changes') return typeof data?.notification_id === 'string' && data.notification_id ? `/updates?id=${data.notification_id}` : '/updates';
  if (type === 'timetable_changes_test') return '/updates';
  return '/';
}
