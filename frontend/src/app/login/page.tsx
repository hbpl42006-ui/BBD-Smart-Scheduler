'use client';
import { CalendarDays, Download, Eye, EyeOff, Loader2, PieChart } from 'lucide-react';
import Image from 'next/image';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { FormEvent, useEffect, useState } from 'react';
import { login, me } from '@/lib/api/auth';

const POINTS = [
  { icon: CalendarDays, text: 'Your weekly timetable' },
  { icon: Download, text: 'Your timetable as a PDF' },
  { icon: PieChart, text: 'Your weekly workload' },
];

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [show, setShow] = useState(false);

  useEffect(() => { me().then(user => router.replace(user.must_change_password ? '/change-password' : '/dashboard')).catch(() => undefined); }, [router]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      const user = await login(email, password);
      await me();
      router.replace(user.must_change_password ? '/change-password' : '/dashboard');
    } catch (err) {
      const status = (err as { response?: { status?: number } }).response?.status;
      setError(status === 401 ? 'Wrong email or password, or the account is inactive. Check them or contact your Timetable Coordinator.'
        : status ? 'Unable to sign in. Please try again.' : 'Unable to connect to the server. Check your internet and try again.');
    } finally { setBusy(false); }
  };

  return (
    <main className="grid min-h-screen bg-canvas lg:grid-cols-[1fr_1.1fr]">
      <aside className="site-navy relative hidden flex-col justify-between p-12 text-white lg:flex">
        <Link href="/" className="flex w-fit items-center gap-3 rounded-lg font-semibold tracking-tight focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white">
          <Image src="/logo.png" alt="" width={40} height={42} priority /> BBD Smart Scheduler
        </Link>
        <div className="space-y-6">
          <h2 className="text-4xl font-semibold leading-tight tracking-tight">Welcome back</h2>
          <ul className="space-y-4 text-lg text-white/85">
            {POINTS.map(({ icon: Icon, text }) => (
              <li key={text} className="flex items-center gap-3"><span className="flex size-10 items-center justify-center rounded-xl bg-white/10"><Icon aria-hidden className="size-5" /></span>{text}</li>
            ))}
          </ul>
        </div>
        <p className="text-sm text-white/60">BBD University, School of Engineering</p>
      </aside>

      <section className="flex items-center justify-center p-5 sm:p-10">
        <div className="w-full max-w-md">
          <Link href="/" className="mb-8 flex w-fit items-center gap-2.5 font-semibold tracking-tight text-ink lg:hidden">
            <Image src="/logo.png" alt="" width={34} height={36} /> BBD Smart Scheduler
          </Link>
          <div className="rounded-2xl border border-slate-200 bg-white p-7 shadow-[0_12px_40px_-16px_rgba(11,42,91,0.25)] sm:p-9">
            <h1 className="text-2xl font-semibold tracking-tight text-ink">Sign in</h1>
            <p className="mt-1 text-[15px] text-muted">Use your university email to open your timetable.</p>
            <form className="mt-7 space-y-5" onSubmit={submit}>
              <div>
                <label htmlFor="email" className="mb-1.5 block text-sm font-medium text-ink">University email</label>
                <input id="email" name="email" type="email" autoComplete="username" required placeholder="name@bbdu.ac.in" value={email} onChange={e => setEmail(e.target.value)}
                  className="block min-h-11 w-full rounded-xl border border-slate-300 bg-white px-3.5 text-base text-ink placeholder:text-slate-400 focus:border-navy focus:outline-none focus:ring-2 focus:ring-navy/25" />
              </div>
              <div>
                <label htmlFor="password" className="mb-1.5 block text-sm font-medium text-ink">Password</label>
                <div className="relative">
                  <input id="password" name="password" type={show ? 'text' : 'password'} autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)}
                    className="block min-h-11 w-full rounded-xl border border-slate-300 bg-white px-3.5 pr-12 text-base text-ink focus:border-navy focus:outline-none focus:ring-2 focus:ring-navy/25" />
                  <button type="button" onClick={() => setShow(value => !value)} aria-label={show ? 'Hide password' : 'Show password'} aria-pressed={show}
                    className="absolute inset-y-0 right-0 flex w-11 items-center justify-center rounded-r-xl text-muted hover:text-navy focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-navy">
                    {show ? <EyeOff aria-hidden className="size-5" /> : <Eye aria-hidden className="size-5" />}
                  </button>
                </div>
              </div>
              {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</p>}
              <button type="submit" disabled={busy}
                className="inline-flex min-h-12 w-full items-center justify-center gap-2 rounded-xl bg-navy px-5 font-semibold text-white shadow-sm transition hover:bg-navy-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-navy focus-visible:ring-offset-2 disabled:opacity-70">
                {busy && <Loader2 aria-hidden className="size-4 animate-spin" />}{busy ? 'Signing in' : 'Sign in'}
              </button>
            </form>
          </div>
          <p className="mt-6 text-center text-sm text-muted">Need help? <Link href="/contact" className="font-medium text-navy hover:underline">Contact</Link></p>
        </div>
      </section>
    </main>
  );
}
