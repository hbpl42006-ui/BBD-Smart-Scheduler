// Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { facultyQueryWords, filterByFacultyQuery, matchesFacultyQuery, normalizeName } from './facultySearch.ts';

// Made up people for the tests, not real faculty.
const people = [
  { id: 'abha', name: 'Dr. Abha Shukla', employee_code: '8707647880' },
  { id: 'praveen', name: 'Mr. Praveen Kumar Sharma', employee_code: '9415012345' },
  { id: 'neha', name: 'Ms.Neha Verma', employee_code: '98765 43210' },
  { id: 'ravi', name: 'Prof. Ravi Shukla', employee_code: 'BBD-77' },
  { id: 'eram', name: 'Er. Eram Khan', employee_code: null },
];
const ids = (query: string) => filterByFacultyQuery(people, query).map(person => person.id);

test('normalizeName drops titles, dots, case and extra spaces', () => {
  assert.equal(normalizeName('Dr. Abha Shukla'), 'abha shukla');
  assert.equal(normalizeName('Mr.Abhishek'), 'abhishek');
  assert.equal(normalizeName('  PROF.  Ravi   Shukla '), 'ravi shukla');
  assert.equal(normalizeName('Er. Eram Khan'), 'eram khan'); // "Er" the title goes, "Eram" the name stays
  assert.equal(normalizeName(null), '');
});

test('a name in any case, anywhere in the name', () => {
  assert.deepEqual(ids('praveen'), ['praveen']);
  assert.deepEqual(ids('SHUKLA'), ['abha', 'ravi']);
  assert.deepEqual(ids('kumar sh'), ['praveen']);
  assert.deepEqual(ids('arma'), ['praveen']);
});

test('titles are ignored in the search and in the name', () => {
  assert.deepEqual(ids('dr abha'), ['abha']);
  assert.deepEqual(ids('abha dr'), ['abha']);
  assert.deepEqual(ids('Dr. Abha'), ['abha']);
  assert.deepEqual(ids('mr shukla'), ['abha', 'ravi']); // a title never limits the result
  assert.deepEqual(ids('neha'), ['neha']); // "Ms.Neha" written without a space
});

test('employee code, full or partial, with or without separators', () => {
  assert.deepEqual(ids('8707647880'), ['abha']);
  assert.deepEqual(ids('7076'), ['abha']);
  assert.deepEqual(ids('9876543210'), ['neha']);
  assert.deepEqual(ids('bbd-77'), ['ravi']);
  assert.deepEqual(ids('bbd77'), ['ravi']);
  assert.deepEqual(ids('shukla 8707'), ['abha']);
});

test('every word must match (AND), in any order', () => {
  assert.deepEqual(ids('shukla ravi'), ['ravi']);
  assert.deepEqual(ids('shukla praveen'), []);
});

test('extra spaces are trimmed', () => {
  assert.deepEqual(ids('   abha    shukla   '), ['abha']);
});

test('no match gives an empty list', () => {
  assert.deepEqual(ids('xyz'), []);
  assert.equal(matchesFacultyQuery({ name: 'Dr. Abha Shukla', employee_code: null }, 'zzz'), false);
});

test('an empty search, or only a title, shows everyone', () => {
  assert.equal(ids('').length, people.length);
  assert.equal(ids('   ').length, people.length);
  assert.equal(ids('dr').length, people.length);
  assert.deepEqual(facultyQueryWords('  Dr.  '), []);
});
