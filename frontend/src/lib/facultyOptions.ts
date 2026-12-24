// The full active faculty list for pickers. GET /faculty/ is paginated (10 a page), so pickers must not use it.
// Plain TypeScript (no React) so it can be unit tested with node --test.
export type FacultyOption = { id: string; name: string; employee_code: string | null; initials: string; department: string; department_name: string };

/** "Dr. Harsh Dev (EMP123) | Computer Science & Engineering". No phone numbers: the API never sends them. */
export function facultyLabel(item: FacultyOption, withDepartment = true) {
  const code = item.employee_code ? ` (${item.employee_code})` : '';
  return `${item.name}${code}${withDepartment && item.department_name ? ` | ${item.department_name}` : ''}`;
}

const fold = (text: string) => text.toLocaleLowerCase('en-IN').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').replace(/[.\s]+/g, ' ').trim();

/** Filter by department id (optional) and a search over name, employee code and initials. */
export function filterFaculty(items: FacultyOption[], query = '', department = '') {
  const words = fold(query).split(' ').filter(Boolean);
  return items.filter(item => {
    if (department && item.department !== department) return false;
    if (!words.length) return true;
    const haystack = fold(`${item.name} ${item.employee_code ?? ''} ${item.initials}`);
    return words.every(word => haystack.includes(word));
  });
}
