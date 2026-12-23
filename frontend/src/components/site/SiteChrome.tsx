import Image from 'next/image';
import Link from 'next/link';
import type { ReactNode } from 'react';

const LINKS = [
  { href: '/features', label: 'Features' },
  { href: '/about', label: 'About' },
  { href: '/faq', label: 'FAQ' },
  { href: '/contact', label: 'Contact' },
];

export function SiteHeader() {
  return (
    <header className="border-b border-slate-200 bg-white">
      <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-4 py-3">
        <Link href="/" className="flex items-center gap-2 font-semibold text-slate-900">
          <Image src="/logo.png" alt="BBD Smart Scheduler logo" width={36} height={38} priority />
          BBD Smart Scheduler
        </Link>
        <nav aria-label="Main" className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm text-slate-700">
          {LINKS.map(link => <Link key={link.href} href={link.href} className="hover:text-blue-900 hover:underline">{link.label}</Link>)}
          <Link href="/login" className="rounded-lg bg-blue-900 px-4 py-2 font-medium text-white hover:bg-blue-800">Sign in</Link>
        </nav>
      </div>
    </header>
  );
}

export function SiteFooter() {
  return (
    <footer className="mt-16 border-t border-slate-200 bg-slate-50">
      <div className="mx-auto max-w-5xl space-y-3 px-4 py-8 text-sm text-slate-600">
        <nav aria-label="Footer" className="flex flex-wrap gap-x-5 gap-y-2">
          <Link href="/" className="hover:underline">Home</Link>
          {LINKS.map(link => <Link key={link.href} href={link.href} className="hover:underline">{link.label}</Link>)}
          <Link href="/login" className="hover:underline">Sign in</Link>
        </nav>
        <p>BBD Smart Scheduler, timetable management for BBD University, School of Engineering.</p>
      </div>
    </footer>
  );
}

export function PageShell({ children }: { children: ReactNode }) {
  return <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-10 text-slate-800">{children}</main>;
}
