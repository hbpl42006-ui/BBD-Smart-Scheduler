// Run with: npm test   (Node's built in test runner, no extra packages)
import assert from 'node:assert/strict';
import { readdirSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { FAQ } from './faq.ts';
import { PRIVATE_ROUTES, PUBLIC_PAGES, SITE_URL, pageMetadata, robotsRules, sitemapEntries } from './seo.ts';

const appDir = join(import.meta.dirname, '..', 'app');
const routeFolders = readdirSync(appDir, { withFileTypes: true })
  .filter(entry => entry.isDirectory() && !entry.name.startsWith('(') && !entry.name.startsWith('_'))
  .map(entry => entry.name);

test('the sitemap lists only the public pages, as absolute urls', () => {
  const urls = sitemapEntries().map(item => item.url);
  assert.deepEqual(urls.sort(), PUBLIC_PAGES.map(page => (page.path === '/' ? SITE_URL : SITE_URL + page.path)).sort());
  for (const url of urls) assert.match(url, /^https:\/\//);
  for (const route of PRIVATE_ROUTES) assert.ok(!urls.some(url => url.includes(`/${route}`)), `private route in sitemap: ${route}`);
  assert.ok(!urls.some(url => /\/api\/|\.pdf|\/login/.test(url)));
  assert.equal(sitemapEntries().find(item => item.url === SITE_URL)?.priority, 1); // "/" is the highest
  assert.ok(sitemapEntries().every(item => item.lastModified instanceof Date));
});

test('every folder under src/app is either public or listed as private (a new private page cannot be forgotten)', () => {
  const publicFolders = PUBLIC_PAGES.map(page => page.path.slice(1)).filter(Boolean);
  for (const folder of routeFolders) {
    if (folder === 'login' || folder === 'api') continue; // login: noindex but crawlable
    assert.ok(PRIVATE_ROUTES.includes(folder) || publicFolders.includes(folder), `src/app/${folder} is not in PRIVATE_ROUTES or PUBLIC_PAGES`);
  }
  for (const route of PRIVATE_ROUTES) assert.ok(routeFolders.includes(route), `PRIVATE_ROUTES has ${route} but src/app/${route} is missing`);
});

test('robots disallows the api and every private route, allows the public pages, and names the sitemap', () => {
  const robots = robotsRules();
  const rule = robots.rules[0];
  assert.equal(robots.sitemap, `${SITE_URL}/sitemap.xml`);
  assert.ok(rule.disallow.includes('/api/'));
  for (const route of PRIVATE_ROUTES) assert.ok(rule.disallow.includes(`/${route}`), `not disallowed: ${route}`);
  // robots rules match by prefix: no disallow may swallow a public page
  for (const page of PUBLIC_PAGES) for (const blocked of rule.disallow) assert.ok(!page.path.startsWith(blocked), `${blocked} blocks ${page.path}`);
  assert.ok(!rule.disallow.includes('/login')); // it must stay crawlable so its noindex is seen
});

test('titles are 50 to 60 characters, descriptions 140 to 160, all unique, brand in every title', () => {
  for (const page of PUBLIC_PAGES) {
    assert.ok(page.title.length >= 50 && page.title.length <= 60, `${page.path} title is ${page.title.length}: ${page.title}`);
    assert.ok(page.description.length >= 140 && page.description.length <= 160, `${page.path} description is ${page.description.length}`);
    assert.match(page.title, /BBD Smart Scheduler/);
  }
  assert.equal(new Set(PUBLIC_PAGES.map(page => page.title)).size, PUBLIC_PAGES.length);
  assert.equal(new Set(PUBLIC_PAGES.map(page => page.description)).size, PUBLIC_PAGES.length);
});

test('public page metadata has a canonical, is indexable, and has share tags', () => {
  for (const page of PUBLIC_PAGES) {
    const meta = pageMetadata(page.path);
    assert.equal(meta.alternates?.canonical, page.path);
    assert.deepEqual(meta.robots, { index: true, follow: true });
    const og = meta.openGraph as { locale: string; images: { width: number; height: number }[] };
    assert.equal(og.locale, 'en_IN');
    assert.deepEqual([og.images[0].width, og.images[0].height], [1200, 630]);
  }
});

test('faq has 6 to 8 real questions', () => {
  assert.ok(FAQ.length >= 6 && FAQ.length <= 8);
  for (const item of FAQ) assert.ok(item.question.endsWith('?') && item.answer.length > 40);
});

test('public copy has no em dash and speaks to faculty', () => {
  const copy = JSON.stringify([FAQ, PUBLIC_PAGES]);
  assert.ok(!copy.includes('\u2014'));
  assert.ok(FAQ.some(item => /faculty/i.test(item.answer)));
  assert.ok(!/google sheet|clash/i.test(copy));
});
