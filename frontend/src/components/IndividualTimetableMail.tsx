'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import axios from 'axios';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  MailChoice, MailOptions, MailPreview, MailStatus, mailOptions, mailStatus, previewMail, retryFailedMail, sendMail, testMail,
} from '@/lib/api/timetableMail';

const field = 'h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm';
const tone: Record<string, string> = { sent: 'bg-green-100 text-green-800', failed: 'bg-red-100 text-red-800', pending: 'bg-amber-100 text-amber-800', skipped: 'bg-slate-100 text-slate-700' };

function message(error: unknown) {
  return axios.isAxiosError(error) && error.response?.data?.detail ? String(error.response.data.detail) : 'Request failed. Please try again.';
}

/** "Email individual timetables": each faculty gets only their own timetable PDF. Always the live (published) timetable. */
export function IndividualTimetableMail() {
  const [options, setOptions] = useState<MailOptions>();
  const [status, setStatus] = useState<MailStatus>();
  const [everyone, setEveryone] = useState(true);
  const [picked, setPicked] = useState<string[]>([]);
  const [search, setSearch] = useState('');
  const [includeEmpty, setIncludeEmpty] = useState(false);
  const [resendAll, setResendAll] = useState(false);
  const [testFaculty, setTestFaculty] = useState('');
  const [previewed, setPreviewed] = useState<{ key: string; data: MailPreview }>();
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [note, setNote] = useState('');

  const choice: MailChoice = useMemo(() => ({ faculty_ids: everyone ? null : picked, include_empty: includeEmpty, resend_all: resendAll }), [everyone, picked, includeEmpty, resendAll]);
  const key = JSON.stringify(choice);
  const preview = previewed && previewed.key === key ? previewed.data : undefined;
  const refresh = useCallback(() => mailStatus().then(setStatus).catch(() => undefined), []);

  useEffect(() => {
    mailOptions().then(setOptions).catch(reason => setError(message(reason)));
    refresh();
  }, [refresh]);

  const running = (status?.counts.pending ?? 0) > 0;
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(refresh, 2500);
    return () => clearInterval(timer);
  }, [running, refresh]);

  const shown = (options?.faculty ?? []).filter(item => item.name.toLowerCase().includes(search.toLowerCase()));
  const toggle = (id: string) => setPicked(list => list.includes(id) ? list.filter(item => item !== id) : [...list, id]);
  const run = async (action: () => Promise<void>) => {
    setBusy(true); setError(''); setNote('');
    try { await action(); } catch (reason) { setError(message(reason)); } finally { setBusy(false); }
  };

  const doPreview = () => run(async () => setPreviewed({ key, data: await previewMail(choice) }));
  const doSend = () => run(async () => {
    const result = await sendMail(choice);
    setConfirming(false); setPreviewed(undefined);
    setNote(result.queued ? `${result.queued} emails queued. They go out slowly, about ${options?.per_minute ?? 20} a minute.` : 'Nothing to send: everyone chosen already has this timetable.');
    await refresh();
  });
  const doTest = () => run(async () => {
    const result = await testMail(testFaculty);
    setNote(`Test email with ${result.faculty}'s timetable sent to ${result.sent_to} only.`);
  });
  const doRetry = () => run(async () => { await retryFailedMail(); await refresh(); });

  const done = (status?.counts.sent ?? 0) + (status?.counts.failed ?? 0);
  return (
    <section className="space-y-4 rounded-2xl border border-slate-200 bg-white p-4 sm:p-6">
      <div>
        <h2 className="text-lg font-semibold">Email individual timetables</h2>
        <p className="text-sm text-slate-600">Each faculty gets one email with only their own timetable PDF. Source: {options ? `${options.version.label} (${options.version.semester})` : 'Live (published)'}. Drafts cannot be sent to faculty.</p>
      </div>
      {options?.message && <p className="rounded-lg bg-amber-50 p-3 text-sm font-medium text-amber-900">{options.message}</p>}
      {options && !options.configured && <p className="rounded-lg bg-red-50 p-3 text-sm text-red-800">Email is not set up on this server.</p>}
      {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-800">{error}</p>}
      {note && <p className="rounded-lg bg-green-50 p-3 text-sm text-green-800">{note}</p>}

      <div className="flex flex-wrap items-center gap-4 text-sm">
        <label className="flex items-center gap-2"><input type="radio" checked={everyone} onChange={() => setEveryone(true)} /> All faculty ({options?.faculty.length ?? 0})</label>
        <label className="flex items-center gap-2"><input type="radio" checked={!everyone} onChange={() => setEveryone(false)} /> Only selected faculty</label>
        <label className="flex items-center gap-2"><input type="checkbox" checked={includeEmpty} onChange={event => setIncludeEmpty(event.target.checked)} /> Include faculty with no classes (short mail, no PDF)</label>
        <label className="flex items-center gap-2"><input type="checkbox" checked={resendAll} onChange={event => setResendAll(event.target.checked)} /> Resend to all (even if already sent)</label>
      </div>
      {!everyone && <div className="space-y-2">
        <Input placeholder="Search faculty" value={search} onChange={event => setSearch(event.target.value)} />
        <div className="max-h-56 overflow-y-auto rounded-lg border border-slate-200 p-2">
          {shown.map(item => <label key={item.id} className="flex items-center gap-2 py-1 text-sm">
            <input type="checkbox" checked={picked.includes(item.id)} onChange={() => toggle(item.id)} /> {item.name}{!item.has_email && <span className="text-xs text-red-700"> (no email)</span>}</label>)}
        </div>
        <p className="text-xs text-slate-500">{picked.length} selected</p>
      </div>}

      <div className="flex flex-wrap gap-3">
        <Button type="button" variant="outline" onClick={doPreview} disabled={busy || (!everyone && picked.length === 0)}>Preview</Button>
        <Button type="button" onClick={() => setConfirming(true)} disabled={busy || !preview || preview.will_send === 0}>Send to faculty</Button>
      </div>
      {preview && <div className="space-y-2 rounded-lg border border-slate-200 p-3 text-sm">
        <p><b>{preview.will_send}</b> emails will be sent{preview.already_sent > 0 && <> ({preview.already_sent} already sent earlier, not repeated)</>}.</p>
        {preview.skipped.length > 0 && <>
          <p className="font-medium">Skipped ({preview.skipped.length}):</p>
          <ul className="max-h-44 list-disc overflow-y-auto pl-5 text-slate-700">{preview.skipped.map(item => <li key={item.name + item.employee_code}>{item.name}: {item.reason}</li>)}</ul></>}
      </div>}

      <div className="flex flex-wrap items-end gap-3 border-t border-slate-200 pt-4">
        <label className="text-sm">Test email (to me only)
          <select className={`${field} mt-1 min-w-64`} value={testFaculty} onChange={event => setTestFaculty(event.target.value)}>
            <option value="">Choose a faculty timetable…</option>
            {(options?.faculty ?? []).map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select></label>
        <Button type="button" variant="outline" onClick={doTest} disabled={busy || !testFaculty}>Send test email to me</Button>
      </div>

      {status && status.rows.length > 0 && <div className="space-y-2 border-t border-slate-200 pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-sm font-medium">{running ? `Sending: ${done} of ${status.total} done` : 'Result'} · sent {status.counts.sent}, failed {status.counts.failed}, skipped {status.counts.skipped}</p>
          {status.counts.failed > 0 && <Button type="button" size="sm" variant="outline" onClick={doRetry} disabled={busy}>Retry failed</Button>}
        </div>
        <div className="max-h-72 overflow-auto rounded-lg border border-slate-200">
          <table className="w-full text-left text-xs"><thead className="bg-slate-50"><tr><th className="p-2">Faculty</th><th className="p-2">Email</th><th className="p-2">Status</th><th className="p-2">Reason</th></tr></thead>
            <tbody>{status.rows.map(row => <tr key={row.id} className="border-t border-slate-100"><td className="p-2">{row.faculty}</td><td className="p-2">{row.email}</td>
              <td className="p-2"><span className={`rounded-full px-2 py-0.5 ${tone[row.status]}`}>{row.status}</span></td><td className="p-2 text-slate-700">{row.error || row.reason}</td></tr>)}</tbody></table>
        </div>
      </div>}

      {confirming && preview && <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true">
        <div className="w-full max-w-md space-y-4 rounded-2xl bg-white p-6 shadow-xl">
          <h3 className="text-lg font-semibold">{preview.will_send} faculty ko unka apna timetable PDF mail jayega. Pakka bhejna hai?</h3>
          {options?.message && <p className="text-sm font-medium text-amber-900">{options.message}</p>}
          <div className="flex justify-end gap-3"><Button type="button" variant="outline" onClick={() => setConfirming(false)} disabled={busy}>Cancel</Button>
            <Button type="button" onClick={doSend} disabled={busy}>{busy ? 'Sending…' : 'Yes, send'}</Button></div>
        </div></div>}
    </section>
  );
}
