import { JsonLd } from '@/components/site/JsonLd';
import { PageShell } from '@/components/site/SiteChrome';
import { FAQ } from '@/lib/faq';
import { pageMetadata } from '@/lib/seo';
import Link from 'next/link';

export const metadata = pageMetadata('/faq');

export default function Faq() {
  return (
    <PageShell>
      <JsonLd data={{
        '@context': 'https://schema.org', '@type': 'FAQPage',
        mainEntity: FAQ.map(item => ({ '@type': 'Question', name: item.question, acceptedAnswer: { '@type': 'Answer', text: item.answer } })),
      }} />
      <h1 className="text-3xl font-bold text-slate-900">BBD Smart Scheduler: frequently asked questions</h1>
      <div className="mt-8 max-w-3xl space-y-6">
        {FAQ.map(item => (
          <section key={item.question}>
            <h2 className="text-xl font-semibold text-slate-900">{item.question}</h2>
            <p className="mt-2 text-lg leading-relaxed text-slate-700">{item.answer}</p>
          </section>
        ))}
      </div>
      <p className="mt-10 text-slate-700">
        More about the product: <Link href="/features" className="text-blue-900 underline">features</Link> and{' '}
        <Link href="/about" className="text-blue-900 underline">about</Link>. Still stuck? <Link href="/contact" className="text-blue-900 underline">Contact us</Link>.
      </p>
    </PageShell>
  );
}
