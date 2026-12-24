// Checks a running site (default: a local production build). Run: npm run build, npm start -- -p 3100, then npm run test:seo
import assert from 'node:assert/strict';
import { test } from 'node:test';

const BASE = process.env.SEO_BASE_URL || 'http://localhost:3100';
const PUBLIC = ['/', '/features', '/about', '/faq', '/contact', '/privacy'];
const PRIVATE = ['/dashboard', '/timetables', '/faculty-workload', '/section-timetables', '/broadcasts', '/login'];
const get = async path => { const response = await fetch(BASE + path, { redirect: 'manual' }); return { response, html: await response.text() }; };
const count = (html, pattern) => (html.match(pattern) || []).length;
const jsonLd = html => [...html.matchAll(/<script type="application\/ld\+json">(.*?)<\/script>/gs)].map(match => JSON.parse(match[1].replace(/\\u003c/g, '<')));

for (const path of PUBLIC) {
  test(`public ${path}: one h1, title, description, canonical, indexable, lang`, async () => {
    const { response, html } = await get(path);
    assert.equal(response.status, 200);
    assert.equal(count(html, /<h1[ >]/g), 1);
    assert.match(html, /<html lang="en"/);
    assert.match(html, /<title>[^<]{50,60}<\/title>/);
    assert.match(html, /<meta name="description" content="[^"]{140,160}"/);
    assert.match(html, new RegExp(`<link rel="canonical" href="https://bbdsmartscheduler\\.elyqon\\.online${path === '/' ? '/?' : path}"`));
    assert.doesNotMatch(html, /name="robots" content="[^"]*noindex/);
    assert.match(html, /property="og:image" content="https:\/\/[^"]+og-image\.png"/);
    assert.match(html, /property="og:locale" content="en_IN"/);
    assert.match(html, /name="twitter:card" content="summary_large_image"/);
  });
}

test('home page has valid WebSite and SoftwareApplication JSON-LD', async () => {
  const { html } = await get('/');
  const types = jsonLd(html).map(item => item['@type']);
  assert.ok(types.includes('WebSite') && types.includes('SoftwareApplication'));
  const app = jsonLd(html).find(item => item['@type'] === 'SoftwareApplication');
  assert.equal(app.applicationCategory, 'EducationalApplication');
  assert.ok(!('aggregateRating' in app) && !('offers' in app)); // no invented ratings or prices
});

test('faq JSON-LD matches the visible text exactly', async () => {
  const { html } = await get('/faq');
  const entity = jsonLd(html).find(item => item['@type'] === 'FAQPage').mainEntity;
  assert.ok(entity.length >= 6);
  const text = html.replace(/<script.*?<\/script>/gs, '').replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;/g, "'").replace(/&amp;/g, '&').replace(/\s+/g, ' ');
  for (const item of entity) {
    assert.ok(text.includes(item.name), `question not visible: ${item.name}`);
    assert.ok(text.includes(item.acceptedAnswer.text), `answer not visible: ${item.name}`);
  }
});

for (const path of PRIVATE) {
  test(`private ${path} carries noindex, nofollow`, async () => {
    const { html } = await get(path);
    assert.match(html, /<meta name="robots" content="noindex, nofollow"/);
  });
}

test('unknown page is a real 404', async () => {
  const { response, html } = await get('/this-page-does-not-exist');
  assert.equal(response.status, 404);
  assert.match(html, /href="\/"/);
});

test('robots.txt and sitemap.xml answer 200 with the right type', async () => {
  const robots = await get('/robots.txt');
  assert.equal(robots.response.status, 200);
  assert.match(robots.response.headers.get('content-type'), /text\/plain/);
  assert.match(robots.html, /Sitemap: https:\/\/bbdsmartscheduler\.elyqon\.online\/sitemap\.xml/);
  assert.match(robots.html, /Disallow: \/api\//);
  assert.match(robots.html, /Disallow: \/dashboard/);
  const sitemap = await get('/sitemap.xml');
  assert.equal(sitemap.response.status, 200);
  assert.match(sitemap.response.headers.get('content-type'), /xml/);
  const urls = [...sitemap.html.matchAll(/<loc>(.*?)<\/loc>/g)].map(match => match[1]);
  assert.equal(urls.length, PUBLIC.length);
  assert.ok(urls.every(url => url.startsWith('https://bbdsmartscheduler.elyqon.online')));
  assert.ok(!urls.some(url => /dashboard|timetables|faculty-|login|api/.test(url)));
});

test('manifest and share image exist', async () => {
  assert.equal((await fetch(BASE + '/manifest.webmanifest')).status, 200);
  const image = await fetch(BASE + '/og-image.png');
  assert.equal(image.status, 200);
  assert.equal(image.headers.get('content-type'), 'image/png');
});

// ---- Public page content: faculty only, no admin talk, no real data, no em dash ----
const ADMIN_WORDS = /Google Sheet|clash|automatic(ally)? generat|draft|coordinator tool/i;
for (const path of PUBLIC) {
  test(`public ${path}: faculty copy only, no em dash, no admin jargon in visible text`, async () => {
    const { html } = await get(path);
    const text = html.replace(/<script[\s\S]*?<\/script>|<style[\s\S]*?<\/style>/g, ' ').replace(/<[^>]+>/g, ' ');
    assert.ok(!/\u2014/.test(text), 'em dash found');
    assert.doesNotMatch(text, ADMIN_WORDS);
    assert.doesNotMatch(text, /will be added here soon/i);
  });
}

test('home page: one Sign in call to action, sticky header, mockup is hidden from assistive tech and uses dummy names', async () => {
  const { html } = await get('/');
  assert.match(html, /Your timetable, always up to date\./);
  assert.match(html, /href="\/login"/);
  assert.match(html, /aria-hidden="true"[^>]*>[\s\S]*Dr\. A\. Sharma/);
  assert.match(html, /Course 101/);
  assert.match(html, /sticky top-0/);
  assert.match(html, /aria-label="(Open|Close) menu"/);
});

test('contact and privacy pages: coordinator card and the contact email', async () => {
  const { html } = await get('/contact');
  assert.match(html, /Contact your department Timetable Coordinator/);
  assert.match(html, /href="mailto:[^"]+@[^"]+"/);
  const privacy = await get('/privacy');
  assert.match(privacy.html, /Deleting your account and data/);
  assert.match(privacy.html, /href="mailto:[^"]+@[^"]+"/);
});

test('login page: labelled fields with the right autocomplete, no prefilled values, noindex', async () => {
  const { html } = await get('/login');
  assert.match(html, /autoComplete="username"|autocomplete="username"/i);
  assert.match(html, /autocomplete="current-password"/i);
  assert.match(html, /placeholder="name@bbdu\.ac\.in"/);
  assert.match(html, /University email/);
  assert.doesNotMatch(html, /<input[^>]*value="[^"]+"[^>]*(type="email"|type="password")/);
  assert.doesNotMatch(html, /Forgot password/i);
  assert.match(html, /<meta name="robots" content="noindex, nofollow"/);
});
