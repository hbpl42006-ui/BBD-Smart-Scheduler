import type { MetadataRoute } from 'next';
import { sitemapEntries } from '@/lib/seo';

// Only the public pages from PUBLIC_PAGES. Never timetables, faculty or downloads.
export default function sitemap(): MetadataRoute.Sitemap {
  return sitemapEntries();
}
