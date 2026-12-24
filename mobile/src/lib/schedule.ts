import type { Page, TemporaryPlan } from '@/api/types';

export type ClassStatus = 'done' | 'current' | 'upcoming';
export type ClassItem = {
  key: string; dayIndex: number; slotIndex: number; span: number;
  start: string; end: string;           // "14:00" (24h, for maths); show with formatTime
  sections: string[]; code: string; subject: string; type: 'Theory' | 'Practical';
  rooms: string[]; online: boolean; lab: boolean; periods: number; marker: string;
  cancelledBy?: string;                 // a training or temporary plan replaces this class on this date
  temporary?: string;                   // an extra session from a plan
};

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
      const id = `${item.code}|${item.type}`;
      const existing = groups.get(id);
      if (existing) {
        if (!existing.sections.includes(item.section)) existing.sections.push(item.section);
        if (!existing.rooms.includes(item.room)) existing.rooms.push(item.room);
        continue;
      }
      const online = item.room.toUpperCase() === 'ONLINE';
      groups.set(id, {
        key: `${dayIndex}-${cell.slot_index}-${id}`, dayIndex, slotIndex: cell.slot_index, span: cell.span,
        start: first?.start ?? '', end: last?.end ?? '',
        sections: [item.section], code: item.code, subject: item.subject, type: item.type,
        rooms: [item.room], online, lab: item.type === 'Practical' || /^lab/i.test(item.room), periods: item.periods, marker: item.marker,
      });
    }
    out.push(...groups.values());
  }
  return out.sort((a, b) => toMinutes(a.start) - toMinutes(b.start));
}

/** Applies the published temporary or training changes of one date on top of that day's regular classes. */
export function applyTemporary(classes: ClassItem[], plans: TemporaryPlan[] | undefined, dateIso: string, dayIndex: number): ClassItem[] {
  if (!plans?.length) return classes;
  const changes = plans.flatMap(plan => plan.changes.filter(change => change.date === dateIso).map(change => ({ plan, change })));
  const result = classes.map(item => {
    const hit = changes.find(({ change }) => change.cancelled && change.original?.start === item.start && item.sections.includes(change.section));
    return hit ? { ...item, cancelledBy: hit.change.reason || hit.plan.title } : item;
  });
  for (const { plan, change } of changes) {
    if (change.kind !== 'new' || !change.new) continue;
    const room = change.new.room;
    result.push({
      key: `tmp-${plan.id}-${change.date}-${change.new.start}-${change.section}`, dayIndex, slotIndex: -1, span: 1,
      start: change.new.start, end: change.new.end, sections: [change.section], code: change.course_code, subject: change.course_name,
      type: 'Theory', rooms: [room], online: room.toUpperCase() === 'ONLINE', lab: /^lab/i.test(room), periods: 1, marker: change.course_code,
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
