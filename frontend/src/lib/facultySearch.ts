// Faculty name search shared by pages: "dr abha", "SHUKLA", "kumar sh" or part of an employee code.
// Plain TypeScript (no React) so it can be unit tested with node --test.

/** Words that are only a title and never help to find a person. */
const TITLES = new Set(['dr', 'mr', 'ms', 'mrs', 'prof', 'er']);

/** Lower case, accents removed, dots and other punctuation turned into spaces, single spaces, trimmed. */
function fold(text: string | null | undefined) {
  return String(text ?? '')
    .toLocaleLowerCase('en-IN')
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim();
}

/** "Dr. Abha Shukla" and "Mr.Abhishek" become "abha shukla" and "abhishek": folded, titles dropped. */
export function normalizeName(text: string | null | undefined) {
  return fold(text).split(' ').filter(word => word && !TITLES.has(word)).join(' ');
}

/** The words of a search box, each of which must match. Titles alone ("dr") leave no words, so everyone matches. */
export function facultyQueryWords(query: string | null | undefined) {
  return normalizeName(query).split(' ').filter(Boolean);
}

export type SearchableFaculty = { name?: string | null; employee_code?: string | null };

/** True when every word of the query is found somewhere in the name or the employee code, in any order. */
export function matchesFacultyQuery(person: SearchableFaculty, query: string | null | undefined) {
  const words = facultyQueryWords(query);
  if (!words.length) return true;
  const code = fold(person.employee_code);
  // The code also without separators, so "8707647880" finds "87076 47880" and "bbd77" finds "BBD-77".
  const haystack = `${normalizeName(person.name)} ${code} ${code.replace(/ /g, '')}`;
  return words.every(word => haystack.includes(word));
}

/** The people who match, in their original order. */
export function filterByFacultyQuery<T extends SearchableFaculty>(people: T[], query: string | null | undefined) {
  return facultyQueryWords(query).length ? people.filter(person => matchesFacultyQuery(person, query)) : people;
}
