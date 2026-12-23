import Link from 'next/link';

export const metadata = { title: { absolute: 'Page not found | BBD Smart Scheduler' }, robots: { index: false, follow: false } };

export default function NotFound() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-4 p-6 text-center">
      <h1 className="text-3xl font-bold text-slate-900">Page not found</h1>
      <p className="text-slate-600">This page does not exist.</p>
      <Link href="/" className="rounded-lg bg-blue-900 px-5 py-2 font-medium text-white hover:bg-blue-800">Go to the BBD Smart Scheduler home page</Link>
    </main>
  );
}
