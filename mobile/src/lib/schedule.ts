import type { Page, TemporaryPlan } from '@/api/types';

export type ClassStatus = 'done' | 'current' | 'upcoming';
export type ClassItem = {
  key: string; dayIndex: number; slotIndex: number; span: number;
  start: string; end: string;           // "14:00" (24h, for maths); show with formatTime
  sections: string[]; code: string; subject: string; type: 'Theory' | 'Practical';
  rooms: string[]; online: boolean;
  labRoom: boolean;                     // the room is a lab (icon only; the class type comes from `type`)
  periods: number; marker: string;
  cancelledBy?: string;                 // a training or temporary plan replaces this class on this date
  temporary?: string;                   // an extra session from a plan
  faculty?: string[];                   // Browse only: who takes the class
};

/** "CSAI 2A" and "CSAI-2A" both show as "CSAI-2A", "CS 4F" as "CS-4F", so one format is used everywhere in the app. */
export function formatSection(name: string): string {
  return name.trim().replace(/^([A-Za-z]+)[\s-]+(\d)/, (_all, letters: string, digit: string) => `${letters.toUpperCase()}-${digit}`);
}

const isLabRoom = (room: string) => /^lab/i.test(room.trim());

export const toMinutes = (hhmm: string) => { const [h, m] = hhmm.split(':').map(Number); return h * 60 + (m || 0); };
export const minutesNow = (now: Date) => now.getHours() * 60 + now.getMinutes();

/** Mon = 0 ... Fri = 4, weekend = null (same numbering as the API rows). */
export const dayIndexOf = (date: Date) => { const d = date.getDay(); return d >= 1 && d <= 5 ? d - 1 : null; };
export const isoDate = (date: Date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;

/**
 * Classes of one weekday from the page model. A cell can hold several items: the same course in the same period for
 * several sections is one combined class ("CSAI-2A, CSAI-2B"); a different course in the same period stays separate.
 */
export function classesForDay(page: Page, dayIndex: number): ClassItem[] {
  const row = page.rows[dayIndex];
  if (!row) return [];
  const out: ClassItem[] = [];
  for (const cell of row.cells) {
    if (cell.kind !== 'class') continue;
    const first = page.slots[cell.slot_index];
    const last = page.slots[Math.min(cell.slot_index + cell.span - 1, page.slots.length - 1)];
    const groups = new Map<string, ClassItem>();
    for (const item of cell.items) {
      // A combined class comes as one item with "CS 2A, CS 2B" and possibly "515, Lab515".
      const sections = item.section.split(/,\s*/).filter(Boolean).map(formatSection);
      const rooms = item.room.split(/,\s*/).filter(Boolean);
      const section = sections[0] ?? formatSection(item.section);
      const id = `${item.code}|${item.type}`;
      const existing = groups.get(id);
      if (existing) {
        for (const name of sections) if (!existing.sections.includes(name)) existing.sections.push(name);
        for (const room of rooms) if (!existing.rooms.includes(room)) existing.rooms.push(room);
        continue;
      }
      groups.set(id, {
        key: `${dayIndex}-${cell.slot_index}-${id}`, dayIndex, slotIndex: cell.slot_index, span: cell.span,
        start: first?.start ?? '', end: last?.end ?? '',
        sections: sections.length ? sections : [section], code: item.code, subject: item.subject, type: item.type,
        rooms: rooms.length ? rooms : [item.room], online: item.room.toUpperCase() === 'ONLINE', labRoom: isLabRoom(rooms[0] ?? item.room), periods: item.periods, marker: item.marker,
      });
    }
    out.push(...groups.values());
  }
  return mergePracticalBlocks(out.sort((a, b) => toMinutes(a.start) - toMinutes(b.start)));
}

/**
 * A practical stored as two back to back one period rows is still one lab block: one card, 10:00 AM to 12:00 PM.
 * (A real two period block already arrives as one cell with span 2.) Theory classes are never merged.
 */
export function mergePracticalBlocks(classes: ClassItem[]): ClassItem[] {
  const out: ClassItem[] = [];
  for (const item of classes) {
    const prev = out[out.length - 1];
    if (prev && prev.type === 'Practical' && item.type === 'Practical' && prev.code === item.code && prev.end === item.start
        && prev.sections.join() === item.sections.join() && prev.rooms.join() === item.rooms.join() && !prev.cancelledBy && !item.cancelledBy) {
      out[out.length - 1] = { ...prev, end: item.end, span: prev.span + item.span, periods: prev.periods + item.periods };
      continue;
    }
    out.push(item);
  }
  return out;
}

/** Applies the published temporary or training changes of one date on top of that day's regular classes. */
export function applyTemporary(classes: ClassItem[], plans: TemporaryPlan[] | undefined, dateIso: string, dayIndex: number): ClassItem[] {
  if (!plans?.length) return classes;
  const changes = plans.flatMap(plan => plan.changes.filter(change => change.date === dateIso).map(change => ({ plan, change })));
  const result = classes.map(item => {
    const hit = changes.find(({ change }) => change.cancelled && change.original?.start === item.start && item.sections.includes(formatSection(change.section)));
    return hit ? { ...item, cancelledBy: hit.change.reason || hit.plan.title } : item;
  });
  for (const { plan, change } of changes) {
    if (change.kind !== 'new' || !change.new) continue;
    const room = change.new.room;
    result.push({
      key: `tmp-${plan.id}-${change.date}-${change.new.start}-${change.section}`, dayIndex, slotIndex: -1, span: 1,
      start: change.new.start, end: change.new.end, sections: [formatSection(change.section)], code: change.course_code, subject: change.course_name,
      type: 'Theory', rooms: [room], online: room.toUpperCase() === 'ONLINE', labRoom: isLabRoom(room), periods: 1, marker: change.course_code,
      temporary: plan.title,
    });
  }
  return result.sort((a, b) => toMinutes(a.start) - toMinutes(b.start));
}

export function classStatus(item: ClassItem, nowMinutes: number): ClassStatus {
  if (nowMinutes >= toMinutes(item.end)) return 'done';
  if (nowMinutes >= toMinutes(item.start)) return 'current';
  return 'upcoming';
}

/** The class happening now, otherwise the next one today. Cancelled classes are skipped. */
export function nextClass(classes: ClassItem[], nowMinutes: number): ClassItem | undefined {
  return classes.find(item => !item.cancelledBy && classStatus(item, nowMinutes) !== 'done');
}

export function countdown(item: ClassItem, nowMinutes: number): string {
  const status = classStatus(item, nowMinutes);
  if (status === 'current') return `Now, ends in ${durationText(toMinutes(item.end) - nowMinutes)}`;
  if (status === 'done') return 'Finished';
  return `in ${durationText(toMinutes(item.start) - nowMinutes)}`;
}

export type ChipTone = 'neutral' | 'soon' | 'now' | 'done';
/** Short chip for the next class: "Now", "in 12 min" (amber within 15 minutes), otherwise "at 2:00 PM". */
export function nextChip(item: ClassItem, nowMinutes: number, format: (hhmm: string) => string): { tone: ChipTone; text: string } {
  const status = classStatus(item, nowMinutes);
  if (status === 'current') return { tone: 'now', text: 'Now' };
  if (status === 'done') return { tone: 'done', text: 'Finished' };
  const minutes = toMinutes(item.start) - nowMinutes;
  if (minutes <= 15) return { tone: 'soon', text: `in ${Math.max(minutes, 0)} min` };
  if (minutes < 60) return { tone: 'neutral', text: `in ${minutes} min` };
  return { tone: 'neutral', text: `at ${format(item.start)}` };
}

/** Classes and teaching time of one day (cancelled classes do not count). */
export function dayStats(classes: ClassItem[]) {
  const live = classes.filter(item => !item.cancelledBy);
  const minutes = live.reduce((sum, item) => sum + toMinutes(item.end) - toMinutes(item.start), 0);
  return { count: live.length, minutes, hours: minutes ? durationText(minutes) : '0 h', first: live[0] };
}

/** The next working day (Mon to Fri) after `from`, free or not. */
export function nextWorkingDay(from: Date): { date: Date; dayIndex: number } {
  for (let step = 1; step <= 7; step += 1) {
    const date = new Date(from.getFullYear(), from.getMonth(), from.getDate() + step);
    const index = dayIndexOf(date);
    if (index !== null) return { date, dayIndex: index };
  }
  return { date: from, dayIndex: 0 };
}

export function durationText(minutes: number) {
  const m = Math.max(0, Math.round(minutes));
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60), rest = m % 60;
  return rest ? `${h} h ${rest} min` : `${h} h`;
}

export const roomLabel = (item: Pick<ClassItem, 'online' | 'rooms'>) => (item.online ? 'Online' : item.rooms.filter(Boolean).join(', ') || 'Room not set');

export function greeting(now: Date) {
  const h = now.getHours();
  return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
}

/** The next working day that has classes, for the weekend or free day message. */
export function nextTeachingDay(page: Page, from: Date): { date: Date; first: ClassItem } | undefined {
  for (let step = 1; step <= 7; step += 1) {
    const date = new Date(from.getFullYear(), from.getMonth(), from.getDate() + step);
    const index = dayIndexOf(date);
    if (index === null) continue;
    const first = classesForDay(page, index)[0];
    if (first) return { date, first };
  }
  return undefined;
}

/** Tablet week layout: grid and detail side by side when wide (landscape), detail under the grid when narrower. */
export function weekLayout(width: number): 'phone' | 'stacked' | 'side' {
  if (width < 600) return 'phone';
  return width >= 1000 ? 'side' : 'stacked';
}
