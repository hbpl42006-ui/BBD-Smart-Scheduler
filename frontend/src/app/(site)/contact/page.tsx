import Link from 'next/link';
import { PageShell } from '@/components/site/SiteChrome';
import { pageMetadata } from '@/lib/seo';

export const metadata = pageMetadata('/contact');

export default function Contact() {
  const email = process.env.NEXT_PUBLIC_CONTACT_EMAIL; // set in Vercel, never hard coded
  return (
    <PageShell>
      <h1 className="text-3xl font-bold text-slate-900">Contact BBD Smart Scheduler</h1>
      <div className="mt-6 max-w-3xl space-y-6 text-lg leading-relaxed text-slate-700">
        <section className="space-y-2">
          <h2 className="text-2xl font-semibold text-slate-900">Account access and questions</h2>
          <p>
            For an account, a question about the system, or a technical problem, write to the BBD Smart Scheduler team
            {email ? <> at <a href={`mailto:${email}`} className="text-blue-900 underline">{email}</a>.</> : '. The contact email address will be added here soon.'}
          </p>
        </section>
        <section className="space-y-2">
          <h2 className="text-2xl font-semibold text-slate-900">Correction in a timetable</h2>
          <p>Please contact the Timetable Coordinator of your department. Timetable details are not shown on this public site.</p>
        </section>
        <p>
          Have an account? <Link href="/login" className="text-blue-900 underline">Sign in</Link>. Or read the{' '}
          <Link href="/faq" className="text-blue-900 underline">FAQ</Link> and <Link href="/features" className="text-blue-900 underline">features</Link>.
        </p>
      </div>
    </PageShell>
  );
}
