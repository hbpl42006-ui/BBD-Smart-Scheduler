'use client';
import {FormEvent,useEffect,useState} from 'react';
import {useRouter} from 'next/navigation';
import {Card,CardContent,CardHeader,CardTitle} from '@/components/ui/card';
import {Button} from '@/components/ui/button';
import {Input} from '@/components/ui/input';
import {changePassword,logout,me} from '@/lib/api/auth';

export default function ChangePasswordPage() {
  const router = useRouter();
  const [forced, setForced] = useState<boolean | null>(null);
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => { me().then(user => setForced(Boolean(user.must_change_password))).catch(() => router.replace('/login')); }, [router]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (next !== confirm) { setError('New passwords do not match.'); return; }
    setBusy(true);
    setError('');
    try {
      await changePassword(current, next);
      router.replace('/dashboard');
    } catch (err) {
      setError((err as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? 'Unable to change the password. Please try again.');
      setBusy(false);
    }
  };

  if (forced === null) return <div className="flex min-h-screen items-center justify-center text-sm text-slate-500">Loading session…</div>;

  const fields = [
    ['Current password', current, setCurrent, 'current-password'],
    ['New password', next, setNext, 'new-password'],
    ['Confirm new password', confirm, setConfirm, 'new-password'],
  ] as const;

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 p-6">
      <Card className="w-full max-w-md">
        <CardHeader>
          <CardTitle className="text-2xl">Change password</CardTitle>
          <p className="text-sm text-slate-500">{forced ? 'Set your own password before you continue.' : 'Choose a new password for your account.'}</p>
        </CardHeader>
        <CardContent>
          <form className="space-y-4" onSubmit={submit}>
            {fields.map(([label, value, set, autoComplete]) => (
              <label key={label} className="block text-sm font-medium">{label}
                <Input className="mt-1" type="password" autoComplete={autoComplete} required value={value} onChange={e => set(e.target.value)} />
              </label>
            ))}
            <p className="text-xs text-slate-500">At least 8 characters; not a common password or only numbers.</p>
            {error && <p role="alert" className="rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>}
            <Button className="w-full" type="submit" disabled={busy}>{busy ? 'Saving…' : 'Save password'}</Button>
            <Button className="w-full" type="button" variant="ghost" onClick={forced ? logout : () => router.back()}>{forced ? 'Sign out' : 'Cancel'}</Button>
          </form>
        </CardContent>
      </Card>
    </main>
  );
}
