import { Mail } from 'lucide-react';
import Link from 'next/link';
import type { ReactNode } from 'react';
import { PageHeading, PageShell } from '@/components/site/SiteChrome';
import { CONTACT_EMAIL } from '@/lib/contact';
import { pageMetadata } from '@/lib/seo';

export const metadata = pageMetadata('/privacy');

// Change this date whenever the text below changes (and the `updated` date of /privacy in src/lib/seo.ts).
const LAST_UPDATED = '25 December 2026';

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-3">
      <h2 className="text-2xl font-semibold tracking-tight text-ink">{title}</h2>
      {children}
    </section>
  );
}

function List({ items }: { items: ReactNode[] }) {
  return <ul className="list-disc space-y-2 pl-6 marker:text-navy">{items.map((item, index) => <li key={index}>{item}</li>)}</ul>;
}

export default function Privacy() {
  const email = CONTACT_EMAIL;
  const contact = email
    ? <a href={`mailto:${email}`} className="font-semibold text-navy hover:underline">{email}</a>
    : <span className="font-semibold text-ink">your department Timetable Coordinator</span>;

  return (
    <PageShell>
      <PageHeading
        eyebrow="Privacy policy"
        title="How BBD Smart Scheduler handles your data."
        intro="This policy covers the BBD Smart Scheduler website and the BBD Smart Scheduler mobile app, used by the faculty and authorised staff (Dean, HOD, Timetable Coordinator and Super Admin) of BBD University, School of Engineering."
      />
      <p className="-mt-6 mb-12 text-sm text-muted">Last updated: {LAST_UPDATED}</p>

      <div className="space-y-12 text-lg leading-relaxed text-muted">
        <Section title="Who we are">
          <p>BBD Smart Scheduler is the timetable system of BBD University, School of Engineering, Lucknow. It is run by the Timetable Coordinator of the School. Faculty use it to see their own weekly timetable, teaching hours and class reminders. Authorised staff (Dean, HOD, Timetable Coordinator and Super Admin) also use it to view the published timetable and the teaching hours of the departments they look after. Accounts are created by the university, there is no public sign up.</p>
        </Section>

        <Section title="What data we collect">
          <List items={[
            <><strong className="text-ink">Account details:</strong> your name, university email, employee code and role. A phone or WhatsApp number is stored only if the university added it to your record.</>,
            <><strong className="text-ink">Sign in details:</strong> your email and password. The password is stored only as a one way hash, so nobody, including us, can read it. After you sign in, the app keeps a sign in token so you stay signed in.</>,
            <><strong className="text-ink">Timetable data:</strong> your classes, sections, rooms, time slots, teaching hours, free day and any temporary changes made by the department.</>,
            <><strong className="text-ink">Reminder settings:</strong> whether class reminders are on, how many minutes before class, quiet days and the morning summary choice.</>,
            <><strong className="text-ink">Records of changes:</strong> who published or changed a timetable and when, and which timetable emails were sent to which address.</>,
          ]} />
          <p>We do <strong className="text-ink">not</strong> collect your location, contacts, photos, files, camera, microphone or advertising ID. The current app version does <strong className="text-ink">not</strong> collect a device push token, because server push notifications are not part of this version. If you use fingerprint or face unlock in the app, your phone checks it itself. Your fingerprint or face never reaches us.</p>
        </Section>

        <Section title="How we use your data">
          <List items={[
            'To sign you in and keep your account secure.',
            'To show you your own timetable, teaching hours, free day and timetable PDF.',
            'To remind you before your classes. Reminders are built on your phone from your timetable and the settings you chose.',
            'To email you your timetable when the department publishes it or changes it.',
          ]} />
          <p>We do not use your data for anything else. There are no ads, and we do not use analytics or tracking tools.</p>
        </Section>

        <Section title="Sharing and security">
          <List items={[
            'Your data is not sold, and it is not shared with any third party.',
            'There are no ads and no advertising or tracking partners in the website or the app.',
            'All data between the app, the website and our server travels over HTTPS (encrypted).',
            'Faculty see only their own timetable. The public pages of this website never show timetables, names or rooms.',
            'Only authorised staff (Dean, HOD, Timetable Coordinator and Super Admin) can view other faculty members\' timetables and teaching hours, and only for the departments they look after. In the mobile app this is read only.',
          ]} />
        </Section>

        <Section title="Data on your phone">
          <p>The app keeps your sign in token in the phone&apos;s secure storage, and a copy of your timetable so it still opens without internet. Your settings, like the reminder sound and voice, are also kept on the phone. When you sign out, the app removes your sign in token, the saved timetable and your profile from the phone.</p>
        </Section>

        <Section title="Deleting your account and data">
          <p>To delete your account and data, email {contact} from your university email address, with the subject <strong className="text-ink">&ldquo;Delete my BBD Smart Scheduler account&rdquo;</strong>. Write your name and employee code in the email.</p>
          <List items={[
            <><strong className="text-ink">How long it takes:</strong> we reply within 7 working days, and the deletion is complete within 30 days of your request.</>,
            <><strong className="text-ink">What is deleted:</strong> your login account, password, email, phone or WhatsApp number, reminder settings and the records of this account&apos;s devices.</>,
            <><strong className="text-ink">What is kept:</strong> published timetables are official university records. Your name and employee code stay on past published timetables, and the records of timetable changes stay with them, but they are no longer linked to any login. Copies in server backups are deleted within 90 days.</>,
          ]} />
          <p>You can also remove all app data from your phone at any time by signing out or uninstalling the app.</p>
        </Section>

        <Section title="Children">
          <p>BBD Smart Scheduler is only for university faculty and staff. It is not meant for children.</p>
        </Section>

        <Section title="Changes to this policy">
          <p>If we change this policy, we update this page and the date at the top.</p>
        </Section>

        <Section title="Contact">
          <p>Questions about this policy or your data: contact {contact}, BBD University, School of Engineering, Lucknow.</p>
          {email && <a href={`mailto:${email}`} className="inline-flex items-center gap-2 font-semibold text-navy hover:underline"><Mail aria-hidden className="size-4" />{email}</a>}
        </Section>

        <p className="text-base">See also: <Link href="/contact" className="font-semibold text-navy hover:underline">Contact</Link> and <Link href="/faq" className="font-semibold text-navy hover:underline">FAQ</Link>.</p>
      </div>
    </PageShell>
  );
}
