// Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { facultyLabel, filterFaculty, type FacultyOption } from './facultyOptions.ts';

const cse = 'dept-cse', ece = 'dept-ece';
const people: FacultyOption[] = Array.from({ length: 128 }, (_, i) => ({
  id: `f${i}`, name: `Faculty ${String(i).padStart(3, '0')}`, employee_code: `EMP${i}`, initials: `F${i}`, department: cse, department_name: 'Computer Science & Engineering',
}));
people.push({ id: 'harsh', name: 'Dr. Harsh Dev', employee_code: null, initials: 'HD', department: cse, department_name: 'Computer Science & Engineering' });
people.push({ id: 'saniya', name: 'Ms. Saniya Zehra', employee_code: 'BBD-77', initials: 'SZ', department: ece, department_name: 'Electronics' });

test('all 130 faculty are offered when nothing is typed', () => {
  assert.equal(filterFaculty(people).length, 130);
});

test('search by name, part of a name, initials or employee code, ignoring case and dots', () => {
  assert.deepEqual(filterFaculty(people, 'harsh').map(p => p.id), ['harsh']);
  assert.deepEqual(filterFaculty(people, 'dr harsh dev').map(p => p.id), ['harsh']);
  assert.deepEqual(filterFaculty(people, 'bbd-77').map(p => p.id), ['saniya']);
  assert.deepEqual(filterFaculty(people, 'SZ').map(p => p.id), ['saniya']);
  assert.equal(filterFaculty(people, 'Faculty 12').length, 10); // 012 and 120 to 127, plus 12x
  assert.equal(filterFaculty(people, 'nobody').length, 0);
});

test('department filter, alone and with a search', () => {
  assert.equal(filterFaculty(people, '', cse).length, 129);
  assert.deepEqual(filterFaculty(people, '', ece).map(p => p.id), ['saniya']);
  assert.equal(filterFaculty(people, 'harsh', ece).length, 0);
});

test('label: name, employee code when there is one, department; never a phone number', () => {
  assert.equal(facultyLabel(people[129]), 'Ms. Saniya Zehra (BBD-77) | Electronics');
  assert.equal(facultyLabel(people[128]), 'Dr. Harsh Dev | Computer Science & Engineering');
  assert.equal(facultyLabel(people[128], false), 'Dr. Harsh Dev');
});
