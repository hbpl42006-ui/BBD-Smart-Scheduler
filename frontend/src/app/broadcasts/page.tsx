'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import axios from 'axios';
import { AdminLayout } from '@/components/layout/AdminLayout';
import { Header } from '@/components/layout/Header';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  Audience, BroadcastDetail, BroadcastOptions, BroadcastSummary, Preview, Scope, broadcastOptions, getBroadcast,
  listBroadcasts, previewBroadcast, retryFailedBroadcast, sendBroadcast,
} from '@/lib/api/broadcasts';
import { me } from '@/lib/api/auth';
import { IndividualTimetableMail } from '@/components/IndividualTimetableMail';

const TRIAL_TEMPLATE = {
  subject: 'Important: Timetable shared earlier was a software trial, not final',
  body: 'Dear Faculty Members,\n\nthe timetable shared with you earlier was generated as part of a trial run (testing) of our new scheduling software. It is not the final timetable. Kindly do not treat it as final. The final timetable will be shared separately once it is ready.',
};
const field = 'h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm';
const tone: Record<string, string> = { done: 'bg-green-100 text-green-800', sending: 'bg-blue-100 text-blue-800', failed: 'bg-red-100 text-red-800', draft: 'bg-slate-100 text-slate-700', sent: 'bg-green-100 text-green-800', pending: 'bg-amber-100 text-amber-800' };

function message(error: unknown) {
  return axios.isAxiosError(error) && error.response?.data?.detail ? String(error.response.data.detail) : 'Request failed. Please try again.';
}

export default function BroadcastsPage() {
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [options, setOptions] = useState<BroadcastOptions>();
  const [subject, setSubject] = useState('');
  const [body, setBody] = useState('');
  const [scope, setScope] = useState<Scope>('all');
  const [departments, setDepartments] = useState<string[]>([]);
  const [people, setPeople] = useState<string[]>([]);
  const [search, setSearch] = useState('');
  const [previewed, setPreviewed] = useState<{ key: string; data: Preview }>();
  const [confirming, setConfirming] = useState(false);
  const [history, setHistory] = useState<BroadcastSummary[]>([]);
  const [detail, setDetail] = useState<BroadcastDetail>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const audience: Audience = useMemo(() => ({ scope, department_ids: departments, faculty_ids: people }), [scope, departments, people]);
  const refresh = useCallback(() => listBroadcasts().then(setHistory).catch(() => undefined), []);

  useEffect(() => {
    me().then(user => {
      const ok = user.role === 'SUPER_ADMIN' || user.role === 'ACADEMIC_ADMIN' || user.is_staff;
      setAllowed(ok);
      if (ok) { broadcastOptions().then(setOptions).catch(reason => setError(message(reason))); refresh(); }
    }).catch(() => setAllowed(false));
  }, [refresh]);

  // Keep progress live while something is sending.
  const sending = history.some(item => item.status === 'sending') || detail?.status === 'sending';
  useEffect(() => {
    if (!sending) return;
    const timer = setInterval(() => { refresh(); if (detail) getBroadcast(detail.id).then(setDetail).catch(() => undefined); }, 2500);
    return () => clearInterval(timer);
  }, [sending, refresh, detail]);

  // A preview only counts for the exact audience it was made for.
  const preview = previewed && previewed.key === JSON.stringify(audience) ? previewed.data : undefined;

  const toggle = (list: string[], set: (v: string[]) => void, id: string) => set(list.includes(id) ? list.filter(x => x !== id) : [...list, id]);
  const ready = subject.trim() && body.trim() && (scope === 'all' || (scope === 'department' ? departments.length : people.length));
  const shown = options?.faculty.filter(f => `${f.name} ${f.employee_code} ${f.department}`.toLowerCase().includes(search.toLowerCase())) ?? [];

  const runPreview = async () => {
    setBusy(true); setError('');
    try { setPreviewed({ key: JSON.stringify(audience), data: await previewBroadcast(audience) }); } catch (reason) { setError(message(reason)); } finally { setBusy(false); }
  };
  const send = async () => {
    setBusy(true); setError('');
    try {
      const created = await sendBroadcast(subject, body, audience);
      setConfirming(false); setPreviewed(undefined); setSubject(''); setBody('');
      await refresh(); setDetail(await getBroadcast(created.id));
    } catch (reason) { setError(message(reason)); setConfirming(false); } finally { setBusy(false); }
  };
  const retry = async (id: string) => {
    setError('');
    try { await retryFailedBroadcast(id); await refresh(); setDetail(await getBroadcast(id)); } catch (reason) { setError(message(reason)); }
  };

  if (allowed === false) return <AdminLayout><Header title="Send Mail to Faculty" /><p className="p-8 text-sm text-slate-600">Only an admin can send mail to faculty.</p></AdminLayout>;

  return (
    <AdminLayout>
      <Header title="Send Mail to Faculty" />
      <div className="mx-auto w-full max-w-5xl space-y-6 p-4 sm:p-8">
        <IndividualTimetableMail />
        {options?.test_mode && <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">Test mode: every mail goes only to the test address, not to faculty.</p>}
        {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}

        <section className="space-y-4 rounded-2xl border border-slate-200 bg-white p-4 sm:p-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-lg font-semibold">New message</h2>
            <Button type="button" variant="outline" onClick={() => { setSubject(TRIAL_TEMPLATE.subject); setBody(TRIAL_TEMPLATE.body); }}>Template: Timetable is not final (testing)</Button>
          </div>
          <label className="block text-sm font-medium">Subject
            <Input className="mt-1" value={subject} maxLength={200} onChange={e => setSubject(e.target.value)} />
            {options?.subject_prefix && <span className="mt-1 block text-xs font-normal text-slate-500">Sent as: {options.subject_prefix} {subject}</span>}
          </label>
          <label className="block text-sm font-medium">Message
            <textarea className="mt-1 block min-h-48 w-full rounded-lg border border-slate-300 p-3 text-sm" value={body} onChange={e => setBody(e.target.value)} />
          </label>

          <div className="space-y-3">
            <p className="text-sm font-medium">Send to</p>
            <div className="flex flex-wrap gap-4 text-sm">
              {([['all', 'All faculty'], ['department', 'Selected departments'], ['faculty', 'Selected faculty']] as const).map(([value, label]) => (
                <label key={value} className="flex items-center gap-2"><input type="radio" name="scope" checked={scope === value} onChange={() => setScope(value)} />{label}</label>
              ))}
            </div>
            {scope === 'department' && <div className="flex flex-wrap gap-3 rounded-lg border p-3 text-sm">
              {options?.departments.map(d => <label key={d.id} className="flex items-center gap-2"><input type="checkbox" checked={departments.includes(d.id)} onChange={() => toggle(departments, setDepartments, d.id)} />{d.name}</label>)}
            </div>}
            {scope === 'faculty' && <div className="space-y-2 rounded-lg border p-3">
              <input className={field} placeholder="Search by name, employee code or department" value={search} onChange={e => setSearch(e.target.value)} />
              <div className="grid max-h-60 gap-1 overflow-y-auto text-sm sm:grid-cols-2">
                {shown.map(f => <label key={f.id} className="flex items-center gap-2"><input type="checkbox" checked={people.includes(f.id)} onChange={() => toggle(people, setPeople, f.id)} />
                  <span>{f.name}{f.employee_code ? ` (${f.employee_code})` : ''}{!f.has_email && <span className="text-red-600"> – no email</span>}</span></label>)}
              </div>
              <p className="text-xs text-slate-500">{people.length} selected</p>
            </div>}
          </div>

          <div className="flex flex-wrap gap-3">
            <Button type="button" variant="outline" disabled={!ready || busy} onClick={runPreview}>Preview</Button>
            <Button type="button" disabled={!preview || preview.recipient_count === 0 || busy || !ready} onClick={() => setConfirming(true)}>Send</Button>
          </div>
          {!preview && <p className="text-xs text-slate-500">Click Preview first to see who will get the mail.</p>}

          {preview && <div className="space-y-2 rounded-lg bg-slate-50 p-4 text-sm">
            <p className="font-medium">{preview.recipient_count} faculty will get this mail.</p>
            {preview.skipped.length > 0 && <div>
              <p className="font-medium text-amber-800">{preview.skipped.length} will not get it:</p>
              <ul className="mt-1 list-disc pl-5 text-slate-700">{preview.skipped.map(s => <li key={s.name + s.employee_code}>{s.name}{s.employee_code ? ` (${s.employee_code})` : ''} – {s.reason}</li>)}</ul>
            </div>}
          </div>}
        </section>

        <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 sm:p-6">
          <h2 className="text-lg font-semibold">History</h2>
          {history.length === 0 ? <p className="text-sm text-slate-500">No mail has been sent yet.</p> : <div className="overflow-x-auto"><table className="w-full text-left text-sm">
            <thead className="text-xs uppercase text-slate-500"><tr><th className="p-2">Subject</th><th className="p-2">When</th><th className="p-2">Sent</th><th className="p-2">Failed</th><th className="p-2">Pending</th><th className="p-2">Status</th><th className="p-2" /></tr></thead>
            <tbody>{history.map(item => <tr key={item.id} className="border-t">
              <td className="p-2">{item.subject}</td>
              <td className="whitespace-nowrap p-2">{new Date(item.created_at).toLocaleString()}</td>
              <td className="p-2">{item.sent_count}/{item.total_count}</td><td className="p-2">{item.failed_count}</td><td className="p-2">{item.pending_count}</td>
              <td className="p-2"><span className={`rounded-full px-2 py-0.5 text-xs ${tone[item.status]}`}>{item.status}</span></td>
              <td className="space-x-2 whitespace-nowrap p-2">
                <Button type="button" variant="outline" size="sm" onClick={() => getBroadcast(item.id).then(setDetail)}>Details</Button>
                {(item.failed_count > 0 || (item.status !== 'sending' && item.pending_count > 0)) && <Button type="button" size="sm" onClick={() => retry(item.id)}>Retry failed</Button>}
              </td></tr>)}</tbody></table></div>}
        </section>

        {detail && <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 sm:p-6">
          <div className="flex items-start justify-between gap-3"><div><h2 className="text-lg font-semibold">{detail.subject}</h2>
            <p className="text-sm text-slate-600">Sent {detail.sent_count} · Failed {detail.failed_count} · Pending {detail.pending_count} · Not sent (no valid email) {detail.skipped_count}</p></div>
            <Button type="button" variant="ghost" size="sm" onClick={() => setDetail(undefined)}>Close</Button></div>
          {detail.status === 'sending' && <div className="h-2 overflow-hidden rounded bg-slate-100"><div className="h-full bg-blue-600 transition-all" style={{ width: `${detail.total_count ? Math.round(((detail.sent_count + detail.failed_count) / detail.total_count) * 100) : 0}%` }} /></div>}
          <div className="max-h-80 overflow-y-auto"><table className="w-full text-left text-sm"><tbody>{detail.recipients.map(r => <tr key={r.id} className="border-t">
            <td className="p-2">{r.name}</td><td className="p-2">{r.email}</td>
            <td className="p-2"><span className={`rounded-full px-2 py-0.5 text-xs ${tone[r.status]}`}>{r.status}</span></td><td className="p-2 text-xs text-red-700">{r.error}</td></tr>)}</tbody></table></div>
        </section>}
      </div>

      {confirming && preview && <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true">
        <div className="w-full max-w-md space-y-4 rounded-2xl bg-white p-6 shadow-xl">
          <h3 className="text-lg font-semibold">{preview.recipient_count} faculty ko mail jayega. Pakka bhejna hai?</h3>
          <p className="text-sm text-slate-600">Subject: {subject}</p>
          <div className="flex justify-end gap-3"><Button type="button" variant="outline" onClick={() => setConfirming(false)} disabled={busy}>Cancel</Button>
            <Button type="button" onClick={send} disabled={busy}>{busy ? 'Sending…' : 'Yes, send'}</Button></div>
        </div></div>}
    </AdminLayout>
  );
}
