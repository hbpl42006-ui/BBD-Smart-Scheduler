import type { Page, TemporaryPlan } from '@/api/types';
import { planReminders, reminderChannel, reminderData, reminderId, routeFor, voiceFromData } from '@/lib/reminderPlan';
import { buildVoiceText } from '@/lib/voice';

const slot = (start: string, end: string, is_break = false) => ({ id: start, is_break, short: '', full: '', start, end });
const item = (section: string, code = 'NCS4402', room = '406', type: 'Theory' | 'Practical' = 'Theory', periods = 1, subject = 'Operating Systems') =>
  ({ marker: `L/${code}`, detail: '', section, room, code, subject, type, periods });
const empty = (slot_index: number) => ({ slot_index, span: 1, kind: 'empty' as const, items: [] });
const lunch = { slot_index: 4, span: 1, kind: 'break' as const, letter: 'L', items: [] };

// Monday: 9:00 combined CSAI-2A + CSAI-2B, 10:00-12:00 lab (one cell, span 2), 2:00 PM LIB, 3:00 PM online.
// Tuesday: practical stored as two single periods at 9:00 and 10:00. Wednesday to Friday: free.
const page: Page = {
  headings: [], faculty: { id: 'f', name: 'Dr. A. Test', employee_code: '-', department: 'CSE' },
  slots: [slot('09:00', '10:00'), slot('10:00', '11:00'), slot('11:00', '12:00'), slot('12:00', '13:00'), slot('13:00', '14:00', true), slot('14:00', '15:00'), slot('15:00', '16:00')],
  rows: [
    { day: 'Mon', day_full: 'Monday', free: false, cells: [
      { slot_index: 0, span: 1, kind: 'class', items: [item('CSAI 2A'), item('CSAI 2B', 'NCS4402', '406')] },
      { slot_index: 1, span: 2, kind: 'class', items: [item('CSAI-2A', 'NCS4452', 'Lab514', 'Practical', 2, 'OS Lab')] },
      empty(3), lunch,
      { slot_index: 5, span: 1, kind: 'class', items: [item('CSAI-2A', 'LIB', '-', 'Theory', 1, 'Library')] },
      { slot_index: 6, span: 1, kind: 'class', items: [item('CS 4F', 'NCS4801', 'ONLINE', 'Theory', 1, 'Cloud')] } ] },
    { day: 'Tue', day_full: 'Tuesday', free: false, cells: [
      { slot_index: 0, span: 1, kind: 'class', items: [item('CSAI-2C', 'NCS4453', 'Lab515', 'Practical', 1, 'ML Lab')] },
      { slot_index: 1, span: 1, kind: 'class', items: [item('CSAI-2C', 'NCS4453', 'Lab515', 'Practical', 1, 'ML Lab')] },
      empty(2), empty(3), lunch, empty(5), empty(6) ] },
    ...['Wed', 'Thu', 'Fri'].map(day => ({ day, day_full: day, free: true, cells: [empty(0)] })),
  ],
  totals: { total: '6', theory: '4', practical: '2', free_days: [] }, subjects: [], has_classes: true, version: 'Live v4',
};

const monday = (h: number, m = 0) => new Date(2026, 11, 28, h, m); // 28 Dec 2026 is a Monday
const options = { leadMinutes: 10, quietDays: [5, 6], facultyName: 'Dr. A. Test', days: 2 };

test('reminders fire lead minutes before; combined sections share one; LIB is skipped', () => {
  const plan = planReminders(page, undefined, monday(7), options);
  expect(plan.map(r => [r.date, r.title, r.fireAt.getHours() * 60 + r.fireAt.getMinutes()])).toEqual([
    ['2026-12-28', 'Class at 9:00 AM', 8 * 60 + 50],
    ['2026-12-28', 'Class at 10:00 AM', 9 * 60 + 50],
    ['2026-12-28', 'Class at 3:00 PM', 14 * 60 + 50],
    ['2026-12-29', 'Class at 9:00 AM', 8 * 60 + 50],
  ]);
  expect(plan[0].body).toBe('CSAI-2A, CSAI-2B | Operating Systems | Room 406');
  expect(plan[0].id).toBe('class-2026-12-28-0900');
  expect(plan[0].data.section_list).toBe('["CSAI-2A","CSAI-2B"]');
});

test('lab blocks remind once, as a lab, both as one cell and as two single periods', () => {
  const plan = planReminders(page, undefined, monday(7), options);
  const lab = plan[1];
  expect(lab.body).toBe('CSAI-2A | OS Lab | Lab514');
  expect(lab.voice).toMatchObject({ roomType: 'lab', isLabBlock: true });
  const tuesday = plan.filter(r => r.date === '2026-12-29');
  expect(tuesday).toHaveLength(1);
  expect(tuesday[0].voice.isLabBlock).toBe(true);
  expect(buildVoiceText(lab.voice, 'en')).toBe('Dr. A. Test, your class starts at 10 AM, section C S A I 2 A, OS Lab, lab 514, two periods.');
});

test('online classes say Online; lead time 30 and a late start', () => {
  const plan = planReminders(page, undefined, monday(7), { ...options, leadMinutes: 30, days: 1 });
  expect(plan[2].body).toBe('CS-4F | Cloud | Online');
  expect(plan[0].fireAt.getHours() * 60 + plan[0].fireAt.getMinutes()).toBe(8 * 60 + 30);
  // Opened at 9:55: the 9:00 class has begun (skipped), the 10:00 lab still gets a reminder straight away.
  const late = planReminders(page, undefined, monday(9, 55), { ...options, days: 1 });
  expect(late[0].title).toBe('Class at 10:00 AM');
  expect(late[0].fireAt.getTime() - monday(9, 55).getTime()).toBeLessThan(5000);
});

test('quiet days and the weekend get nothing; free days get nothing', () => {
  expect(planReminders(page, undefined, monday(7), { ...options, quietDays: [0, 1] })).toEqual([]);
  const saturday = new Date(2026, 11, 26, 7);
  expect(planReminders(page, undefined, saturday, { ...options, days: 2 })).toEqual([]); // Saturday and Sunday
  const wednesday = new Date(2026, 11, 30, 7);
  expect(planReminders(page, undefined, wednesday, { ...options, days: 3 })).toEqual([]); // Wed to Fri free
});

test('a published temporary change cancels a class and adds its replacement', () => {
  const plans: TemporaryPlan[] = [{ id: 'p', title: 'AI Workshop', event_type: 'WORKSHOP', start_date: '2026-12-28', end_date: '2026-12-28', changes: [
    { date: '2026-12-28', day: 'Monday', section: 'CSAI 2A', course_code: 'NCS4402', course_name: 'Operating Systems', kind: 'cancelled', cancelled: true,
      original: { time: '', start: '09:00', end: '10:00', room: '406' }, new: null, reason: 'Workshop' },
    { date: '2026-12-28', day: 'Monday', section: 'CSAI 2A', course_code: 'WORKSHOP', course_name: 'AI Workshop', kind: 'new', cancelled: false,
      original: null, new: { time: '', start: '11:00', end: '12:00', room: '601' }, reason: '' },
  ] }];
  const plan = planReminders(page, plans, monday(7), { ...options, days: 1 });
  expect(plan.map(r => r.title)).toEqual(['Class at 10:00 AM', 'Class at 11:00 AM', 'Class at 3:00 PM']);
  expect(plan[1].body).toBe('CSAI-2A | AI Workshop | Room 601');
});

test('reminder data is found in a background task payload (dataString) and in notification content', () => {
  const data = { type: 'class_reminder', date: '2026-12-28', time_24h: '09:00', section_list: '["CSAI-2A"]', course_name: 'OS', room: '406', room_type: 'classroom', is_lab_block: 'false', faculty_name: 'Dr. A' };
  expect(reminderData({ data: { dataString: JSON.stringify(data) }, notification: null })).toEqual(data);
  expect(reminderData({ request: { content: { data } } })).toEqual(data);
  expect(reminderData({ data: { type: 'timetable_published' } })).toBeNull();
  expect(reminderId('2026-12-28', '09:00')).toBe('class-2026-12-28-0900');
  expect(voiceFromData(data)).toEqual({ facultyName: 'Dr. A', time24: '09:00', sections: ['CSAI-2A'], courseName: 'OS', room: '406', roomType: 'classroom', isLabBlock: false });
});

test('tapping a notification opens the right screen; channels are versioned per sound', () => {
  expect(routeFor({ type: 'class_reminder', date: '2026-12-29' })).toBe('/week?day=1');
  expect(routeFor({ type: 'temporary_plan' })).toBe('/week');
  expect(routeFor({ type: 'timetable_published' })).toBe('/');
  expect(reminderChannel('chime')).toBe('class-reminders-chime-v1');
});
