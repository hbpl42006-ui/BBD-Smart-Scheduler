import Link from 'next/link';
import { PageShell } from '@/components/site/SiteChrome';
import { pageMetadata } from '@/lib/seo';

export const metadata = pageMetadata('/about');

export default function About() {
  return (
    <PageShell>
      <h1 className="text-3xl font-bold text-slate-900">About BBD Smart Scheduler</h1>
      <div className="mt-6 max-w-3xl space-y-8 text-lg leading-relaxed text-slate-700">
        <section className="space-y-3">
          <h2 className="text-2xl font-semibold text-slate-900">What the project is</h2>
          <p>
            BBD Smart Scheduler is a timetable management system built for BBD University, School of Engineering. It replaces timetables
            that were kept in many separate sheets with one system for the BBD University timetable and the BBD School of Engineering timetable.
          </p>
        </section>
        <section className="space-y-3">
          <h2 className="text-2xl font-semibold text-slate-900">What it covers</h2>
          <p>
            Section timetables, faculty timetables and room allocation are planned together, so a room or a teacher is never booked twice.
            It also reports faculty workload and produces the printed timetables as PDF. See all <Link href="/features" className="text-blue-900 underline">features</Link>.
          </p>
        </section>
        <section className="space-y-3">
          <h2 className="text-2xl font-semibold text-slate-900">Who uses it</h2>
          <p>
            Administrators, department heads, timetable coordinators and faculty of the School of Engineering. The application is private and
            works with university accounts. If you have an account, <Link href="/login" className="text-blue-900 underline">sign in</Link>.
            Otherwise read the <Link href="/faq" className="text-blue-900 underline">FAQ</Link> or <Link href="/contact" className="text-blue-900 underline">get in touch</Link>.
          </p>
        </section>
      </div>
    </PageShell>
  );
}
