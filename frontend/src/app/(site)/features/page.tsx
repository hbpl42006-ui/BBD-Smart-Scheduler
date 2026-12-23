import Link from 'next/link';
import { PageShell } from '@/components/site/SiteChrome';
import { pageMetadata } from '@/lib/seo';

export const metadata = pageMetadata('/features');

const GROUPS: { title: string; items: [string, string][] }[] = [
  {
    title: 'Building the timetable',
    items: [
      ['Automatic timetable generation', 'The automatic timetable generator for colleges places theory classes, labs and multi period blocks into the weekly slots of each section.'],
      ['Clash checks', 'Room, faculty and section clashes are checked. A version with blocking clashes cannot be approved or published.'],
      ['Drafts, review and publish', 'Changes are made in a draft. A draft is reviewed, approved and then published as the live timetable. Older versions are kept.'],
      ['Sync from Google Sheet', 'A department can keep its timetable in a Google Sheet. Sync reads it, lists problems and clashes, and creates a draft for review.'],
    ],
  },
  {
    title: 'Timetables and PDFs',
    items: [
      ['Section, faculty and room timetables', 'Each section, faculty member and room has a timetable view.'],
      ['PDF for every section', 'One PDF with all section timetables, one page per section, from the live timetable or the latest draft.'],
      ['Individual faculty timetable PDFs', 'One page per faculty member with their classes, weekly hours, free day and the Head and Dean signature blocks.'],
    ],
  },
  {
    title: 'Faculty and communication',
    items: [
      ['Faculty workload and availability', 'Weekly hours split into theory and practical, free days, and workload policies for faculty workload and timetable management.'],
      ['Email to faculty on publish', 'When a timetable is published, each selected faculty member can be emailed only their own timetable PDF.'],
      ['Broadcast mail', 'Administrators can send a message to all faculty or to selected faculty.'],
      ['Training and temporary schedules', 'Plan training weeks and temporary changes on top of the regular timetable, with a clash check.'],
    ],
  },
  {
    title: 'Access and privacy',
    items: [
      ['Role based access', 'Administrators, department heads, timetable coordinators and faculty see only what their role allows.'],
      ['Private data', 'Timetables, faculty details and room data are shown only after signing in. The public pages describe the product only.'],
    ],
  },
];

export default function Features() {
  return (
    <PageShell>
      <h1 className="text-3xl font-bold text-slate-900">Features of BBD Smart Scheduler</h1>
      <p className="mt-3 max-w-3xl text-lg text-slate-700">
        Everything the School of Engineering needs to plan, check, publish and share the BBD University timetable.
      </p>
      {GROUPS.map(group => (
        <section key={group.title} className="mt-10 space-y-4">
          <h2 className="text-2xl font-semibold text-slate-900">{group.title}</h2>
          <ul className="grid gap-4 sm:grid-cols-2">
            {group.items.map(([title, text]) => (
              <li key={title} className="rounded-xl border border-slate-200 p-4">
                <h3 className="font-semibold text-slate-900">{title}</h3>
                <p className="mt-1 text-slate-700">{text}</p>
              </li>
            ))}
          </ul>
        </section>
      ))}
      <p className="mt-10 text-slate-700">
        Questions? See the <Link href="/faq" className="text-blue-900 underline">FAQ</Link> or{' '}
        <Link href="/about" className="text-blue-900 underline">read about the project</Link>.{' '}
        Already have an account? <Link href="/login" className="text-blue-900 underline">Sign in</Link>.
      </p>
    </PageShell>
  );
}
