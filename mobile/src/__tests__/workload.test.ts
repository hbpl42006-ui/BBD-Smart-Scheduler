import { pdfFileName } from '@/lib/pdf';
import { safeEmployeeCode } from '@/lib/prefs';

jest.mock('expo-file-system', () => ({ File: class {}, Paths: {} }));
jest.mock('expo-sharing', () => ({}));
jest.mock('expo-secure-store', () => ({}));
jest.mock('@react-native-async-storage/async-storage', () => require('@react-native-async-storage/async-storage/jest/async-storage-mock'));

test('PDF file name: faculty name and version, safe characters only', () => {
  expect(pdfFileName('Mr. Satish Kumar Singh', 'Live v4')).toBe('Timetable_Mr_Satish_Kumar_Singh_Live_v4.pdf');
  expect(pdfFileName('', '')).toBe('Timetable_Faculty_Live.pdf');
});

test('a mobile number in the employee code column is never shown on the profile', () => {
  expect(safeEmployeeCode('9838549850')).toBe('-');
  expect(safeEmployeeCode('+91 98385 49850')).toBe('-');
  expect(safeEmployeeCode('BBD-1042')).toBe('BBD-1042');
  expect(safeEmployeeCode(null)).toBe('-');
});
