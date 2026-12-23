// One list, used for the visible FAQ and for the FAQPage structured data, so the two always match.
export const FAQ: { question: string; answer: string }[] = [
  {
    question: 'What is BBD Smart Scheduler?',
    answer: 'BBD Smart Scheduler is a web application that plans and publishes academic timetables for BBD University, School of Engineering. It keeps section, faculty and room timetables together in one place.',
  },
  {
    question: 'Who can use it?',
    answer: 'It is used by the people who run timetables at the School of Engineering, such as administrators, department heads and timetable coordinators, and by faculty who sign in to see their own timetable. Accounts are created by the university.',
  },
  {
    question: 'Can I see a timetable without an account?',
    answer: 'No. Timetables, faculty details and room data are private and are shown only after signing in. The public pages of this site only describe the product.',
  },
  {
    question: 'How does it avoid clashes?',
    answer: 'The scheduler checks room, faculty and section clashes while a timetable is built. A timetable that still has blocking clashes cannot be published.',
  },
  {
    question: 'Can the timetable be prepared in Google Sheets?',
    answer: 'Yes. A department can keep its timetable in a Google Sheet and use Sync from Google Sheet. The app reads the sheet, reports problems and clashes, and creates a draft that an administrator can review before publishing.',
  },
  {
    question: 'Does every faculty member get their own timetable?',
    answer: 'Yes. Each faculty member has an individual timetable with weekly hours, and a PDF of it can be downloaded. When a timetable is published, faculty can be emailed only their own timetable PDF.',
  },
  {
    question: 'Is there a PDF of all timetables?',
    answer: 'Yes. Signed in administrators can download one PDF with every section timetable, or one PDF with every faculty timetable, from the published version or the latest draft.',
  },
  {
    question: 'How do I get access or report a mistake in my timetable?',
    answer: 'Please use the contact page. For a correction to a timetable, contact the Timetable Coordinator of your department.',
  },
];
