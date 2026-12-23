import Link from 'next/link';
import { JsonLd } from '@/components/site/JsonLd';
import { PageShell } from '@/components/site/SiteChrome';
import { SessionRedirect } from '@/components/site/SessionRedirect';
import { SITE_NAME, SITE_URL, PUBLIC_PAGES, pageMetadata } from '@/lib/seo';

export const metadata = pageMetadata('/');

const HIGHLIGHTS = [
  ['Automatic, clash free timetables', 'The scheduler places classes and checks room, faculty and section clashes. A timetable with blocking clashes cannot be published.'],
  ['Section, faculty and room timetables', 'Every section, every faculty member and every room has its own timetable view, ready to print as PDF.'],
  ['Faculty workload and availability', 'See weekly teaching hours (theory and practical) and free days for each faculty member.'],
  ['Sync from Google Sheet', 'Keep the timetable in a Google Sheet. One click reads it, reports problems and clashes, and prepares a draft.'],
  ['Individual faculty timetable PDFs', 'Each faculty member gets a PDF with only their own classes, with Head and Dean signature blocks.'],
  ['Email to faculty on publish', 'When a timetable is published, faculty can be emailed only their own timetable PDF.'],
];

export default function Home() {
  const description = PUBLIC_PAGES[0].description;
  return (
    <PageShell>
      <SessionRedirect />
      <JsonLd data={{
        '@context': 'https://schema.org', '@type': 'WebSite', name: SITE_NAME, url: SITE_URL,
        alternateName: 'BBD University timetable scheduler', inLanguage: 'en-IN',
      }} />
      <JsonLd data={{
        '@context': 'https://schema.org', '@type': 'SoftwareApplication', name: SITE_NAME, url: SITE_URL,
        applicationCategory: 'EducationalApplication', operatingSystem: 'Web', description,
      }} />
      <JsonLd data={{
        '@context': 'https://schema.org', '@type': 'EducationalOrganization', name: 'Babu Banarasi Das University, School of Engineering',
      }} />
      <section className="space-y-5 py-6">
        <h1 className="text-4xl font-bold tracking-tight text-slate-900 sm:text-5xl">BBD Smart Scheduler</h1>
        <p className="text-xl text-slate-700">University timetable scheduling for BBD University, School of Engineering.</p>
        <p className="max-w-3xl text-lg leading-relaxed text-slate-700">
          BBD Smart Scheduler is a web based timetable scheduler. It builds clash free section, faculty and room timetables for the
          BBD University School of Engineering timetable, shows faculty workload, and sends every faculty member their own timetable PDF.
        </p>
        <div className="flex flex-wrap gap-3 pt-2">
          <Link href="/login" className="rounded-lg bg-blue-900 px-6 py-3 font-medium text-white hover:bg-blue-800">Sign in</Link>
          <Link href="/features" className="rounded-lg border border-slate-300 px-6 py-3 font-medium text-slate-800 hover:bg-slate-50">See all features</Link>
        </div>
      </section>

      <section className="space-y-4 py-8">
        <h2 className="text-2xl font-semibold text-slate-900">What it does</h2>
        <ul className="grid gap-4 sm:grid-cols-2">
          {HIGHLIGHTS.map(([title, text]) => (
            <li key={title} className="rounded-xl border border-slate-200 p-4">
              <h3 className="font-semibold text-slate-900">{title}</h3>
              <p className="mt-1 text-slate-700">{text}</p>
            </li>
          ))}
        </ul>
        <p><Link href="/features" className="text-blue-900 underline">Read about every feature</Link></p>
      </section>

      <section className="space-y-3 py-4">
        <h2 className="text-2xl font-semibold text-slate-900">Who it is for</h2>
        <p className="max-w-3xl text-slate-700">
          It is built for the people who run the BBD School of Engineering timetable: administrators, department heads, timetable coordinators
          and faculty. The application is private. Timetables and faculty details are shown only after signing in.
          Learn more <Link href="/about" className="text-blue-900 underline">about the project</Link>, read the{' '}
          <Link href="/faq" className="text-blue-900 underline">frequently asked questions</Link>, or{' '}
          <Link href="/contact" className="text-blue-900 underline">contact us</Link>.
        </p>
      </section>
    </PageShell>
  );
}
