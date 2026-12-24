import type { Page, TemporaryPlan } from '@/api/types';
import { columnWidths } from '@/components/schedule/WeekGrid';
import { applyTemporary, classesForDay, classStatus, countdown, dayIndexOf, durationText, nextClass, nextTeachingDay, roomLabel, toMinutes } from '@/lib/schedule';

jest.mock('@/theme/ThemeProvider', () => ({ useTheme: () => ({}) }));

const slot = (start: string, end: string, is_break = false) => ({ id: start, is_break, short: '', full: '', start, end });
const item = (section: string, code = 'NCS4402', room = '406', type: 'Theory' | 'Practical' = 'Theory', periods = 1) =>
  ({ marker: `L/${code}`, detail: '', section, room, code, subject: code === 'NCS4402' ? 'Operating Systems' : 'Lab work', type, periods });
const empty = (slot_index: number) => ({ slot_index, span: 1, kind: 'empty' as const, items: [] });

const page: Page = {
  headings: [], faculty: { id: 'f', name: 'Dr. A. Test', employee_code: '-', department: 'CSE' },
  slots: [slot('09:00', '10:00'), slot('10:00', '11:00'), slot('11:00', '12:00'), slot('12:00', '13:00'), slot('13:00', '14:00', true), slot('14:00', '15:00'), slot('15:00', '16:00')],
  rows: [
    { day: 'Mon', day_full: 'Monday', free: false, cells: [
      { slot_index: 0, span: 1, kind: 'class', items: [item('CSAI-2A'), item('CSAI-2B', 'NCS4402', '407')] },   // combined class
      { slot_index: 1, span: 2, kind: 'class', items: [item('CSAI-2A', 'NCS4452', 'Lab514', 'Practical', 2)] }, // two period lab
      empty(3), { slot_index: 4, span: 1, kind: 'break', letter: 'L', items: [] },
      { slot_index: 5, span: 1, kind: 'class', items: [item('CS 4F', 'NCS4801', 'ONLINE')] }, empty(6) ] },
    { day: 'Tue', day_full: 'Tuesday', free: true, cells: [empty(0), empty(1), empty(2), empty(3), { slot_index: 4, span: 1, kind: 'break', letter: 'U', items: [] }, empty(5), empty(6)] },
  ],
  totals: { total: '6', theory: '4', practical: '2', free_days: ['Tue'] }, subjects: [], has_classes: true, version: 'Live v4',
};

test('a day maps to classes in time order with 24h start and end from the slots', () => {
  const monday = classesForDay(page, 0);
  expect(monday.map(c => [c.start, c.end, c.span])).toEqual([['09:00', '10:00', 1], ['10:00', '12:00', 2], ['14:00', '15:00', 1]]);
});

test('same course in the same period for two sections is one combined class', () => {
  const [first] = classesForDay(page, 0);
  expect(first.sections).toEqual(['CSAI-2A', 'CSAI-2B']);
  expect(roomLabel(first)).toBe('406, 407');
});

test('a two period practical is one lab block, and online classes show "Online" instead of a room', () => {
  const [, lab, online] = classesForDay(page, 0);
  expect(lab.lab && lab.type === 'Practical' && lab.span === 2).toBe(true);
  expect(online.online).toBe(true);
  expect(roomLabel(online)).toBe('Online');
  expect(classesForDay(page, 1)).toEqual([]); // free day
});

test('status, next class and countdown follow the clock', () => {
  const monday = classesForDay(page, 0);
  expect(classStatus(monday[0], toMinutes('08:35'))).toBe('upcoming');
  expect(countdown(monday[0], toMinutes('08:35'))).toBe('in 25 min');
  expect(classStatus(monday[1], toMinutes('10:30'))).toBe('current');
  expect(countdown(monday[1], toMinutes('10:30'))).toBe('Now, ends in 1 h 30 min');
  expect(nextClass(monday, toMinutes('12:10'))?.start).toBe('14:00');
  expect(nextClass(monday, toMinutes('15:30'))).toBeUndefined();
  expect(durationText(130)).toBe('2 h 10 min');
});

test('a published training replaces the regular class on that date and adds my own sessions', () => {
  const plans: TemporaryPlan[] = [{ id: 'p', title: 'IBM week', event_type: 'TRAINING', start_date: '2026-12-28', end_date: '2027-01-01', changes: [
    { date: '2026-12-28', day: 'Mon', section: 'CSAI-2A', course_code: 'NCS4402', course_name: 'Operating Systems', kind: 'cancelled', cancelled: true,
      original: { time: '9:00 AM - 10:00 AM', start: '09:00', end: '10:00', room: '406' }, new: null, reason: 'IBM training' },
    { date: '2026-12-28', day: 'Mon', section: 'CSAI-2A', course_code: 'SPECIAL_CLASS', course_name: 'Revision', kind: 'new', cancelled: false,
      original: null, new: { time: '12:00 PM - 1:00 PM', start: '12:00', end: '13:00', room: '410' }, reason: 'IBM week' },
    { date: '2026-12-29', day: 'Tue', section: 'CSAI-2A', course_code: 'X', course_name: 'Other day', kind: 'new', cancelled: false,
      original: null, new: { time: '', start: '09:00', end: '10:00', room: '1' }, reason: '' }]}];
  const monday = applyTemporary(classesForDay(page, 0), plans, '2026-12-28', 0);
  expect(monday.map(c => [c.start, c.cancelledBy ?? '', c.temporary ?? ''])).toEqual([
    ['09:00', 'IBM training', ''], ['10:00', '', ''], ['12:00', '', 'IBM week'], ['14:00', '', '']]);
  expect(nextClass(monday, toMinutes('08:00'))?.start).toBe('10:00'); // the cancelled 9 AM class is skipped
});

test('weekdays map Monday to 0 and the weekend to null; the next teaching day skips the free day', () => {
  expect(dayIndexOf(new Date(2026, 11, 28))).toBe(0);  // Monday
  expect(dayIndexOf(new Date(2026, 11, 26))).toBeNull(); // Saturday
  const next = nextTeachingDay(page, new Date(2026, 11, 28)); // Monday -> Tuesday is free -> next Monday
  expect(next?.date.getDate()).toBe(4);
  expect(next?.first.start).toBe('09:00');
});

test('tablet grid columns: narrow lunch column, equal period columns, never too thin', () => {
  const widths = columnWidths(page, 1000);
  expect(widths[4]).toBe(44);
  expect(new Set(widths.filter((_, i) => i !== 4)).size).toBe(1);
  expect(Math.min(...columnWidths(page, 300))).toBe(44);
  expect(columnWidths(page, 300)[0]).toBe(112);
});
