'use client';

import { Menu, X } from 'lucide-react';
import Image from 'next/image';
import Link from 'next/link';
import { useEffect, useState, type ReactNode } from 'react';

export const NAV_LINKS = [
  { href: '/features', label: 'Features' },
  { href: '/about', label: 'About' },
  { href: '/faq', label: 'FAQ' },
  { href: '/contact', label: 'Contact' },
];

export const buttonPrimary = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-xl bg-navy px-5 py-2.5 text-[15px] font-semibold text-white shadow-sm transition hover:bg-navy-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-navy focus-visible:ring-offset-2';
export const buttonSecondary = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-5 py-2.5 text-[15px] font-semibold text-ink transition hover:border-navy hover:text-navy focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-navy focus-visible:ring-offset-2';

export function SiteHeader() {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return;
    const close = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpen(false); };
    window.addEventListener('keydown', close);
    return () => window.removeEventListener('keydown', close);
  }, [open]);

  return (
    <header className="sticky top-0 z-40 border-b border-slate-200/70 bg-white/80 backdrop-blur-md">
      <div className="mx-auto flex h-16 max-w-[1120px] items-center justify-between gap-4 px-5">
        <Link href="/" className="flex items-center gap-2.5 rounded-lg font-semibold tracking-tight text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-navy">
          <Image src="/logo.png" alt="" width={34} height={36} priority />
          <span>BBD Smart Scheduler</span>
        </Link>
        <nav aria-label="Main" className="hidden items-center gap-1 md:flex">
          {NAV_LINKS.map(link => (
            <Link key={link.href} href={link.href} className="rounded-lg px-3 py-2 text-[15px] font-medium text-muted transition hover:bg-slate-100 hover:text-navy focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-navy">{link.label}</Link>
          ))}
          <Link href="/login" className={`${buttonPrimary} ml-2`}>Sign in</Link>
        </nav>
        <button type="button" className="inline-flex size-11 items-center justify-center rounded-lg text-ink hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-navy md:hidden"
          aria-expanded={open} aria-controls="mobile-menu" aria-label={open ? 'Close menu' : 'Open menu'} onClick={() => setOpen(value => !value)}>
          {open ? <X aria-hidden className="size-6" /> : <Menu aria-hidden className="size-6" />}
        </button>
      </div>
      {open && (
        <nav id="mobile-menu" aria-label="Mobile" className="border-t border-slate-200 bg-white px-5 pb-5 pt-3 md:hidden">
          <ul className="space-y-1">
            {NAV_LINKS.map(link => (
              <li key={link.href}><Link href={link.href} onClick={() => setOpen(false)} className="block rounded-lg px-3 py-3 text-base font-medium text-ink hover:bg-slate-100">{link.label}</Link></li>
            ))}
          </ul>
          <Link href="/login" onClick={() => setOpen(false)} className={`${buttonPrimary} mt-3 w-full`}>Sign in</Link>
        </nav>
      )}
    </header>
  );
}

export function SiteFooter() {
  return (
    <footer className="border-t border-slate-200 bg-white">
      <div className="mx-auto grid max-w-[1120px] gap-8 px-5 py-12 md:grid-cols-[1.4fr_1fr]">
        <div className="space-y-3">
          <div className="flex items-center gap-2.5 font-semibold tracking-tight text-ink">
            <Image src="/logo.png" alt="" width={30} height={32} />
            BBD Smart Scheduler
          </div>
          <p className="max-w-sm text-sm leading-relaxed text-muted">Your weekly timetable, workload and PDF in one place, for the faculty of BBD University, School of Engineering.</p>
        </div>
        <nav aria-label="Footer" className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm sm:grid-cols-3 md:justify-items-start">
          <Link href="/" className="py-1 text-muted hover:text-navy">Home</Link>
          {NAV_LINKS.map(link => <Link key={link.href} href={link.href} className="py-1 text-muted hover:text-navy">{link.label}</Link>)}
          <Link href="/privacy" className="py-1 text-muted hover:text-navy">Privacy policy</Link>
          <Link href="/login" className="py-1 font-medium text-navy hover:underline">Sign in</Link>
        </nav>
      </div>
      <div className="border-t border-slate-100">
        <p className="mx-auto max-w-[1120px] px-5 py-5 text-xs text-muted">BBD University, School of Engineering. &copy; {new Date().getFullYear()} BBD Smart Scheduler.</p>
      </div>
    </footer>
  );
}

/** Narrow reading column used by About, FAQ and Contact. */
export function PageShell({ children, wide = false }: { children: ReactNode; wide?: boolean }) {
  return <main className={`mx-auto w-full flex-1 px-5 py-14 text-ink md:py-20 ${wide ? 'max-w-[1120px]' : 'max-w-[820px]'}`}>{children}</main>;
}

export function PageHeading({ eyebrow, title, intro }: { eyebrow: string; title: string; intro?: string }) {
  return (
    <div className="site-hero-in mb-12 space-y-3">
      <p className="text-sm font-semibold uppercase tracking-[0.12em] text-crimson">{eyebrow}</p>
      <h1 className="text-4xl font-semibold leading-tight tracking-tight text-ink md:text-5xl">{title}</h1>
      {intro && <p className="max-w-2xl text-lg leading-relaxed text-muted">{intro}</p>}
    </div>
  );
}
