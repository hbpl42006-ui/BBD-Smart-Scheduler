// Everything the search engines see: site address, public pages, private routes.
// Plain TypeScript with no framework imports, so the unit test can load it directly.
import type { Metadata } from 'next';

export const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL || 'https://bbdsmartscheduler.elyqon.online').replace(/\/+$/, '');
export const SITE_NAME = 'BBD Smart Scheduler';
export const OG_IMAGE = { url: '/og-image.png', width: 1200, height: 630, alt: 'BBD Smart Scheduler, university timetable scheduling for BBD University' };

export type PublicPage = {
  path: string; title: string; description: string;
  changeFrequency: 'weekly' | 'monthly' | 'yearly'; priority: number;
  updated: string; // date the page text last changed (YYYY-MM-DD), shown to search engines as lastmod
};

/** The only pages that may be indexed. Add a page here and it appears in the sitemap and gets its metadata. */
export const PUBLIC_PAGES: PublicPage[] = [
  {
    path: '/', updated: '2026-12-23', changeFrequency: 'weekly', priority: 1,
    title: 'BBD Smart Scheduler | Faculty Timetable, BBD University',
    description: 'Your timetable, always up to date. BBD Smart Scheduler gives every faculty member of BBD University, School of Engineering, a weekly timetable and PDF.',
  },
  {
    path: '/features', updated: '2026-12-23', changeFrequency: 'monthly', priority: 0.8,
    title: 'Features | My Timetable and Workload, BBD Smart Scheduler',
    description: 'See your weekly timetable, hours split into theory and practical, your free day, room and section details, and download your timetable as a PDF.',
  },
  {
    path: '/about', updated: '2026-12-23', changeFrequency: 'monthly', priority: 0.6,
    title: 'About BBD Smart Scheduler | BBD School of Engineering',
    description: 'BBD Smart Scheduler replaces many separate timetable sheets with one system, built for the faculty of BBD University, School of Engineering.',
  },
  {
    path: '/faq', updated: '2026-12-23', changeFrequency: 'monthly', priority: 0.7,
    title: 'FAQ | BBD Smart Scheduler Faculty Timetable Questions',
    description: 'Answers for faculty: who can sign in, what to do if you cannot, how to download your timetable, why it changed and how your data stays private.',
  },
  {
    path: '/contact', updated: '2026-12-23', changeFrequency: 'yearly', priority: 0.4,
    title: 'Contact | BBD Smart Scheduler Account and Timetable Help',
    description: 'Need your account or found a mistake in your timetable? Contact your department Timetable Coordinator. Timetable data is never shown on this public site.',
  },
  {
    path: '/privacy', updated: '2026-12-24', changeFrequency: 'yearly', priority: 0.3,
    title: 'Privacy Policy | BBD Smart Scheduler Web and Mobile App',
    description: 'How BBD Smart Scheduler handles faculty data: what is collected, why, how it stays private, and how to ask the Timetable Coordinator to delete your account.',
  },
];

/** Top level folders of src/app that need a login. They are disallowed in robots.txt and never in the sitemap. */
export const PRIVATE_ROUTES = [
  'academic-reconciliation', 'academic-setup', 'approvals', 'broadcasts', 'change-password', 'course-offerings', 'courses',
  'dashboard', 'faculty', 'faculty-arrangements', 'faculty-timetable', 'faculty-workload', 'faculty-workload-policies',
  'my-timetable', 'my-workload', 'notifications', 'reports', 'room-allocation', 'rooms-labs', 'section-timetables',
  'settings', 'system', 'temporary-schedules', 'time-slot-templates', 'time-slots', 'timetables', 'training-schedules',
];

export const absolute = (path: string) => `${SITE_URL}${path === '/' ? '' : path}`;

/** Full metadata for one public page, from the PUBLIC_PAGES list. */
export function pageMetadata(path: string): Metadata {
  const page = PUBLIC_PAGES.find(item => item.path === path);
  if (!page) throw new Error(`Not a public page: ${path}`);
  return {
    title: { absolute: page.title },
    description: page.description,
    alternates: { canonical: path },
    robots: { index: true, follow: true },
    openGraph: { type: 'website', siteName: SITE_NAME, locale: 'en_IN', url: path, title: page.title, description: page.description, images: [OG_IMAGE] },
    twitter: { card: 'summary_large_image', title: page.title, description: page.description, images: [OG_IMAGE.url] },
  };
}

export function sitemapEntries() {
  return PUBLIC_PAGES.map(page => ({ url: absolute(page.path), lastModified: new Date(page.updated), changeFrequency: page.changeFrequency, priority: page.priority }));
}

export function robotsRules() {
  return {
    rules: [{ userAgent: '*', allow: '/', disallow: ['/api/', ...PRIVATE_ROUTES.map(route => `/${route}`)] }],
    sitemap: `${SITE_URL}/sitemap.xml`,
  };
}
