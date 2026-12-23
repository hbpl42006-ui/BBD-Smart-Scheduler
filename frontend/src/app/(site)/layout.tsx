import { Inter } from 'next/font/google';
import type { ReactNode } from 'react';
import { SiteFooter, SiteHeader } from '@/components/site/SiteChrome';

// Self hosted by next/font, only the weights the pages use, text shows at once in a fallback font (swap).
const inter = Inter({ subsets: ['latin'], display: 'swap', weight: ['400', '500', '600', '700'] });

// The public pages. Everything outside this folder needs a login.
export default function SiteLayout({ children }: { children: ReactNode }) {
  return (
    <div className={`${inter.className} flex min-h-screen flex-col bg-white text-[17px] leading-[1.6] text-ink`}>
      <SiteHeader />
      {children}
      <SiteFooter />
    </div>
  );
}
