import { Inter } from 'next/font/google';
import type { ReactNode } from 'react';
import { SiteFooter, SiteHeader } from '@/components/site/SiteChrome';

// Only the weights the pages use, loaded with display swap so text shows at once in a fallback font.
const inter = Inter({ subsets: ['latin'], display: 'swap', weight: ['400', '600', '700'] });

// The public marketing pages. Everything outside this folder needs a login.
export default function SiteLayout({ children }: { children: ReactNode }) {
  return (
    <div className={`${inter.className} flex min-h-screen flex-col bg-white`}>
      <SiteHeader />
      {children}
      <SiteFooter />
    </div>
  );
}
