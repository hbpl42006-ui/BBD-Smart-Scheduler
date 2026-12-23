import { LifeBuoy, Mail } from 'lucide-react';
import Link from 'next/link';
import { PageHeading, PageShell, buttonPrimary } from '@/components/site/SiteChrome';
import { pageMetadata } from '@/lib/seo';

export const metadata = pageMetadata('/contact');

export default function Contact() {
  const email = process.env.NEXT_PUBLIC_CONTACT_EMAIL; // set in Vercel, never hard coded
  return (
    <PageShell>
      <PageHeading eyebrow="Contact" title="We are here to help." />
      <div className="site-hero-in-2 rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
        <span className="mb-5 inline-flex size-12 items-center justify-center rounded-xl bg-navy/10 text-navy"><LifeBuoy aria-hidden className="size-6" /></span>
        <p className="text-xl leading-relaxed text-ink">Need your account or found a mistake in your timetable? Contact your department Timetable Coordinator.</p>
        {email && <a href={`mailto:${email}`} className={`${buttonPrimary} mt-6`}><Mail aria-hidden className="size-4" />Email us</a>}
      </div>
      <p className="mt-8 text-muted">Already have an account? <Link href="/login" className="font-semibold text-navy hover:underline">Back to sign in</Link></p>
    </PageShell>
  );
}
