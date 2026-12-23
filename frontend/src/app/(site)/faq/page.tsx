import { ChevronDown } from 'lucide-react';
import { JsonLd } from '@/components/site/JsonLd';
import { PageHeading, PageShell } from '@/components/site/SiteChrome';
import { FAQ } from '@/lib/faq';
import { pageMetadata } from '@/lib/seo';

export const metadata = pageMetadata('/faq');

export default function Faq() {
  return (
    <PageShell>
      <JsonLd data={{
        '@context': 'https://schema.org', '@type': 'FAQPage',
        mainEntity: FAQ.map(item => ({ '@type': 'Question', name: item.question, acceptedAnswer: { '@type': 'Answer', text: item.answer } })),
      }} />
      <PageHeading eyebrow="FAQ" title="Questions from faculty." />
      <div className="divide-y divide-slate-200 rounded-2xl border border-slate-200 bg-white">
        {FAQ.map(item => (
          <details key={item.question} className="group p-1">
            <summary className="flex min-h-14 cursor-pointer list-none items-center justify-between gap-4 rounded-xl px-5 py-3 text-left text-lg font-semibold tracking-tight marker:hidden focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-navy [&::-webkit-details-marker]:hidden">
              <h2 className="text-lg font-semibold">{item.question}</h2>
              <ChevronDown aria-hidden className="size-5 shrink-0 text-muted transition group-open:rotate-180" />
            </summary>
            <p className="px-5 pb-5 leading-relaxed text-muted">{item.answer}</p>
          </details>
        ))}
      </div>
    </PageShell>
  );
}
