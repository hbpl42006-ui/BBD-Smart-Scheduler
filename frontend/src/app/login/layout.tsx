import { Inter } from 'next/font/google';
import type { Metadata } from 'next';
import type { ReactNode } from 'react';

const inter = Inter({ subsets: ['latin'], display: 'swap', weight: ['400', '500', '600', '700'] });

export const metadata: Metadata = {
  title: { absolute: 'Sign in | BBD Smart Scheduler' },
  description: 'Sign in to BBD Smart Scheduler with your university email.',
  robots: { index: false, follow: false },
};

export default function LoginLayout({ children }: { children: ReactNode }) {
  return <div className={`${inter.className} min-h-screen`}>{children}</div>;
}
