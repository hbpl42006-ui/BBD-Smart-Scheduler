import { CalendarDays, Clock, Download, EyeOff, Layers, LockKeyhole, Mail, MapPin, Smartphone, SunMedium, PieChart, BellRing } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import Link from 'next/link';
import { PageHeading, buttonPrimary } from '@/components/site/SiteChrome';
import { pageMetadata } from '@/lib/seo';

export const metadata = pageMetadata('/features');

const GROUPS: { title: string; items: { icon: LucideIcon; title: string; text: string }[] }[] = [
  { title: 'Your timetable', items: [
    { icon: CalendarDays, title: 'My weekly timetable', text: 'A clear grid of your week, with your free day highlighted.' },
    { icon: MapPin, title: 'Room and section details', text: 'Every class shows its section and room, with full details on tap.' },
    { icon: Layers, title: 'Temporary changes on top', text: 'Training weeks and other temporary schedules appear over your regular timetable.' },
    { icon: Download, title: 'Download as PDF', text: 'One PDF of your own timetable, ready to print or share.' },
  ] },
  { title: 'Your workload', items: [
    { icon: PieChart, title: 'Weekly hours split', text: 'Total hours with theory and practical shown separately.' },
    { icon: SunMedium, title: 'Free day', text: 'See at a glance which day of the week you are free.' },
  ] },
  { title: 'Stay informed', items: [
    { icon: Mail, title: 'Email on publish', text: 'Get your timetable PDF by email when a new version is published.' },
    { icon: BellRing, title: 'Always the latest', text: 'You see the published timetable, so it matches what the department announced.' },
    { icon: Smartphone, title: 'Phone, tablet and laptop', text: 'Works in any modern browser, and the grid scrolls sideways on small screens.' },
    { icon: Clock, title: 'Times in AM and PM', text: 'Every time is shown in the 12 hour format.' },
  ] },
  { title: 'Private and secure', items: [
    { icon: LockKeyhole, title: 'Sign in with your university email', text: 'Accounts are created by the university.' },
    { icon: EyeOff, title: 'Only your own data', text: 'You see your own timetable only. This public site shows no timetable data.' },
  ] },
];

export default function Features() {
  return (
    <main className="mx-auto w-full max-w-[1120px] flex-1 px-5 py-14 md:py-20">
      <PageHeading eyebrow="Features" title="Everything you need to know about your week." intro="BBD Smart Scheduler is built around one question: what do I teach, where and when?" />
      <div className="space-y-16">
        {GROUPS.map(group => (
          <section key={group.title} aria-labelledby={group.title.replace(/\s/g, '-')}>
            <h2 id={group.title.replace(/\s/g, '-')} className="site-reveal mb-6 text-2xl font-semibold tracking-tight">{group.title}</h2>
            <ul className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
              {group.items.map(({ icon: Icon, title, text }) => (
                <li key={title} className="site-reveal site-card rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
                  <span className="mb-4 inline-flex size-10 items-center justify-center rounded-xl bg-navy/10 text-navy"><Icon aria-hidden className="size-5" /></span>
                  <h3 className="text-lg font-semibold tracking-tight">{title}</h3>
                  <p className="mt-1.5 leading-relaxed text-muted">{text}</p>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
      <div className="mt-20 rounded-3xl bg-canvas p-10 text-center">
        <h2 className="text-2xl font-semibold tracking-tight">Ready to see your week?</h2>
        <Link href="/login" className={`${buttonPrimary} mt-5`}>Sign in</Link>
      </div>
    </main>
  );
}
