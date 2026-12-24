import { formatRange, formatTime, localizeTimes } from '@/lib/time';

test('24 hour values show as 12 hour with AM and PM', () => {
  expect(['09:00', '12:00', '13:00', '14:00', '16:00', '17:00', '00:30'].map(formatTime))
    .toEqual(['9:00 AM', '12:00 PM', '1:00 PM', '2:00 PM', '4:00 PM', '5:00 PM', '12:30 AM']);
  expect(formatTime('13:05:00')).toBe('1:05 PM');
  expect(formatRange('13:00', '14:00')).toBe('1:00 PM - 2:00 PM');
});

test('times inside a sentence are rewritten and plain text is left alone', () => {
  expect(localizeTimes('Class at 16:00 and 09:30')).toBe('Class at 4:00 PM and 9:30 AM');
  expect(localizeTimes('Room 205, version 4')).toBe('Room 205, version 4');
});
