import Link from 'next/link';
import { PageHeading, PageShell, buttonPrimary } from '@/components/site/SiteChrome';
import { pageMetadata } from '@/lib/seo';

export const metadata = pageMetadata('/about');

export default function About() {
  return (
    <PageShell>
      <PageHeading eyebrow="About" title="Built for BBD University, School of Engineering." intro="BBD Smart Scheduler is the one place where faculty find their own timetable." />
      <div className="space-y-12 text-lg leading-relaxed text-muted">
        <section className="site-reveal space-y-3">
          <h2 className="text-2xl font-semibold tracking-tight text-ink">Why it exists</h2>
          <p>Timetables used to live in many separate sheets. Finding your own classes meant opening several files and hoping they were the latest. BBD Smart Scheduler replaces them with one system, so the timetable you see is the one the department published.</p>
        </section>
        <section className="site-reveal space-y-3">
          <h2 className="text-2xl font-semibold tracking-tight text-ink">Who it is for</h2>
          <p>Faculty of the School of Engineering. The university creates your account, and you sign in with your university email to see your own weekly timetable, your hours and your PDF.</p>
        </section>
        <section className="site-reveal space-y-3">
          <h2 className="text-2xl font-semibold tracking-tight text-ink">Your privacy</h2>
          <p>You see only your own timetable. This public site never shows timetables, names or rooms.</p>
        </section>
        <Link href="/login" className={buttonPrimary}>Sign in</Link>
      </div>
    </PageShell>
  );
}
