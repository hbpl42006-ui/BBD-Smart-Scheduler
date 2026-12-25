import { changeAccessibilityLabel, changeLabel, changesOf, slotLine, updateSubtitle, type TimetableChange, type UpdateItem } from '@/lib/changes';
import { routeFor } from '@/lib/reminderPlan';

// Made up classes, not real data.
const fri = { day_name: 'Friday', day_short: 'Fri', time: '9:00 AM - 10:00 AM', short_time: '9-10', room: '405', section: 'CS-4L',
  course_code: 'KCS401', course_short: 'DC', course_name: 'Data Compression', class_type: 'Theory' };
const mon = { ...fri, day_name: 'Monday', day_short: 'Mon', time: '2:00 PM - 3:00 PM', short_time: '2-3', room: '406' };
const moved: TimetableChange = { type: 'MOVED', summary: 'DC CS-4L moved Fri 9-10 to Mon 2-3, room 405 to 406', old: fri, new: mon, room_changed: true };
const added: TimetableChange = { type: 'ADDED', summary: 'New: DC CS-4L Mon 2-3 in 406', old: null, new: mon };

const update = (changes: TimetableChange[], event = 'TIMETABLE_UPDATED'): UpdateItem => ({
  id: 'n1', event_type: event, title: 'Your timetable changed', message: 'text', is_read: false, created_at: '2026-12-25T08:13:00Z',
  metadata: { version: 36, previous_version: 35, changes },
});

test('labels say what kind of change it is', () => {
  expect(changeLabel(moved)).toBe('Moved, new room');
  expect(changeLabel({ ...moved, room_changed: false })).toBe('Moved');
  expect(changeLabel(added)).toBe('New class');
});

test('a slot line has day, time, subject, section and room; a missing side says Nothing', () => {
  expect(slotLine(fri)).toBe('Fri 9:00 AM - 10:00 AM, DC CS-4L, room 405');
  expect(slotLine(null)).toBe('Nothing');
});

test('the Updates row counts the changes', () => {
  expect(updateSubtitle(update([moved, added]))).toBe('Version 36, 2 changes');
  expect(updateSubtitle(update([moved]))).toBe('Version 36, 1 change');
  expect(updateSubtitle(update([added], 'TIMETABLE_PUBLISHED'))).toBe('Version 36 published');
});

test('a first publish is not shown as a list of changes', () => {
  expect(changesOf(update([added], 'TIMETABLE_PUBLISHED'))).toEqual([]);
  expect(changesOf(update([moved]))).toHaveLength(1);
});

test('screen readers hear the old and the new class', () => {
  expect(changeAccessibilityLabel(added)).toBe('New class. Was Nothing. Now Mon 2:00 PM - 3:00 PM, DC CS-4L, room 406.');
});

test('no em dash in anything the app shows', () => {
  const text = [changeLabel(moved), slotLine(fri), updateSubtitle(update([moved])), changeAccessibilityLabel(moved)].join(' ');
  expect(text).not.toContain('\u2014');
});

test('a tapped change push opens Updates with that change', () => {
  expect(routeFor({ type: 'timetable_changes', notification_id: 'abc' })).toBe('/updates?id=abc');
  expect(routeFor({ type: 'timetable_changes', notification_id: '' })).toBe('/updates');
  expect(routeFor({ type: 'timetable_changes_test' })).toBe('/updates');
});
