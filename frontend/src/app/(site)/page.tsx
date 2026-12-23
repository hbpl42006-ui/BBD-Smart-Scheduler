import { ArrowRight, Download, Eye, Mail, LogIn, CalendarDays } from 'lucide-react';
import Link from 'next/link';
import { HeroMockup } from '@/components/site/HeroMockup';
import { JsonLd } from '@/components/site/JsonLd';
import { SessionRedirect } from '@/components/site/SessionRedirect';
import { buttonPrimary } from '@/components/site/SiteChrome';
import { FAQ } from '@/lib/faq';
import { PUBLIC_PAGES, SITE_NAME, SITE_URL, pageMetadata } from '@/lib/seo';

export const metadata = pageMetadata('/');

const BENEFITS = [
  { icon: Eye, title: 'See', text: 'Your weekly timetable as a clear grid, with your free day highlighted and the room and section for every class.' },
  { icon: Download, title: 'Download', text: 'Get your own timetable as a PDF, ready to print or share, with the same classes you see on screen.' },
  { icon: Mail, title: 'Stay informed', text: 'Receive your timetable by email when a new version is published, and see temporary changes on top of it.' },
];
const STEPS = [
  { icon: LogIn, title: 'Sign in', text: 'Use your university email and the password given to you.' },
  { icon: CalendarDays, title: 'Open My Timetable', text: 'Your classes, hours and free day are already there.' },
  { icon: Download, title: 'Download or get it by email', text: 'Save the PDF, or wait for the email when a new version is published.' },
];

export default function Home() {
  const description = PUBLIC_PAGES[0].description;
  return (
    <main className="flex-1">
      <SessionRedirect />
      <JsonLd data={{ '@context': 'https://schema.org', '@type': 'WebSite', name: SITE_NAME, url: SITE_URL, alternateName: 'BBD University timetable scheduler', inLanguage: 'en-IN' }} />
      <JsonLd data={{ '@context': 'https://schema.org', '@type': 'SoftwareApplication', name: SITE_NAME, url: SITE_URL, applicationCategory: 'EducationalApplication', operatingSystem: 'Web', description }} />
      <JsonLd data={{ '@context': 'https://schema.org', '@type': 'EducationalOrganization', name: 'Babu Banarasi Das University, School of Engineering' }} />

      <section className="site-navy relative overflow-hidden text-white">
        <div className="mx-auto grid max-w-[1120px] grid-cols-1 items-center gap-14 px-5 py-16 md:py-24 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)] lg:gap-10 lg:py-28">
          <div className="min-w-0 space-y-6">
            <p className="site-hero-in inline-flex max-w-full rounded-full border border-white/20 bg-white/10 px-3 py-1 text-sm font-medium text-white/90">For faculty of BBD University, School of Engineering</p>
            <h1 className="site-hero-in-2 text-4xl font-semibold leading-[1.1] tracking-tight sm:text-5xl lg:text-[56px]">Your timetable, always up to date.</h1>
            <p className="site-hero-in-2 max-w-xl text-lg leading-relaxed text-white/80">
              BBD Smart Scheduler gives every faculty member of BBD University, School of Engineering, their own weekly timetable, workload and PDF, in one place.
            </p>
            <div className="site-hero-in-3 flex flex-wrap items-center gap-4 pt-2">
              <Link href="/login" className="inline-flex min-h-12 items-center justify-center gap-2 rounded-xl bg-white px-6 py-3 font-semibold text-navy shadow-lg transition hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white focus-visible:ring-offset-2 focus-visible:ring-offset-navy">
                Sign in <ArrowRight aria-hidden className="size-4" />
              </Link>
              <Link href="/features" className="rounded-lg px-2 py-2 font-medium text-white/90 underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white">See features</Link>
            </div>
          </div>
          <div className="site-hero-in-3 min-w-0 px-3 pb-6 lg:px-8"><HeroMockup /></div>
        </div>
      </section>

      <section className="mx-auto max-w-[1120px] px-5 py-20 md:py-28">
        <div className="site-reveal mb-12 max-w-2xl space-y-3">
          <p className="text-sm font-semibold uppercase tracking-[0.12em] text-crimson">Made for you</p>
          <h2 className="text-3xl font-semibold tracking-tight md:text-4xl">Everything about your week, without asking anyone.</h2>
        </div>
        <ul className="grid gap-5 md:grid-cols-3">
          {BENEFITS.map(({ icon: Icon, title, text }) => (
            <li key={title} className="site-reveal site-card rounded-2xl border border-slate-200 bg-white p-7 shadow-sm">
              <span className="mb-5 inline-flex size-11 items-center justify-center rounded-xl bg-navy/10 text-navy"><Icon aria-hidden className="size-5" /></span>
              <h3 className="text-xl font-semibold tracking-tight">{title}</h3>
              <p className="mt-2 leading-relaxed text-muted">{text}</p>
            </li>
          ))}
        </ul>
      </section>

      <section className="bg-canvas">
        <div className="mx-auto max-w-[1120px] px-5 py-20 md:py-28">
          <h2 className="site-reveal mb-12 text-3xl font-semibold tracking-tight md:text-4xl">How it works</h2>
          <ol className="grid gap-5 md:grid-cols-3">
            {STEPS.map(({ icon: Icon, title, text }, index) => (
              <li key={title} className="site-reveal relative rounded-2xl border border-slate-200 bg-white p-7">
                <span className="mb-4 flex size-9 items-center justify-center rounded-full bg-crimson text-sm font-bold text-white">{index + 1}</span>
                <h3 className="flex items-center gap-2 text-lg font-semibold tracking-tight"><Icon aria-hidden className="size-5 text-navy" />{title}</h3>
                <p className="mt-2 leading-relaxed text-muted">{text}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section className="mx-auto max-w-[1120px] px-5 py-20 md:py-28">
        <div className="mb-10 flex flex-wrap items-end justify-between gap-4">
          <h2 className="site-reveal text-3xl font-semibold tracking-tight md:text-4xl">Quick answers</h2>
          <Link href="/faq" className="font-semibold text-navy hover:underline">All questions</Link>
        </div>
        <div className="divide-y divide-slate-200 rounded-2xl border border-slate-200 bg-white">
          {FAQ.slice(0, 3).map(item => (
            <div key={item.question} className="p-6">
              <h3 className="font-semibold tracking-tight">{item.question}</h3>
              <p className="mt-2 leading-relaxed text-muted">{item.answer}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="px-5 pb-20 md:pb-28">
        <div className="site-navy mx-auto max-w-[1120px] rounded-3xl px-6 py-14 text-center text-white md:py-20">
          <h2 className="text-3xl font-semibold tracking-tight md:text-4xl">Open your timetable</h2>
          <p className="mx-auto mt-3 max-w-lg text-white/80">Sign in with your university email to see your week.</p>
          <Link href="/login" className={`${buttonPrimary} mt-7 !bg-white !text-navy hover:!bg-slate-100`}>Sign in <ArrowRight aria-hidden className="size-4" /></Link>
        </div>
      </section>
    </main>
  );
}
