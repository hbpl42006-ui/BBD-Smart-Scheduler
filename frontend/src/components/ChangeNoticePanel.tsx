'use client';

import axios from 'axios';
import { useEffect, useState } from 'react';
import { Button } from '@/components/ui/button';
import { apiClient } from '@/lib/api/client';

type Slot = { day_name: string; time: string; room: string; section: string; course_code: string; course_name: string; class_type: string };
type Change = { type: string; summary: string; old: Slot | null; new: Slot | null; room_changed?: boolean };
type Person = { faculty_id: string; name: string; employee_code: string; changes_count: number; changes: Change[]; has_app: boolean; has_account: boolean };
type Preview = {
  version_no: number; previous_version_no: number | null; first_publish: boolean; push_configured: boolean; push_test_mode: boolean;
  faculty: Person[]; faculty_count: number; no_faculty_affected: boolean; skipped_no_code: { faculty_id: string; name: string }[];
};
type Summary = {
  total: number;
  push: { sent: number; failed: number; pending: number; no_app: number; not_configured: number; off: number };
  email: { sent: number; failed: number; pending: number };
};

const detail = (error: unknown) => axios.isAxiosError(error) && error.response?.data?.detail ? String(error.response.data.detail) : 'Request failed. Please try again.';
const slotText = (slot: Slot) => `${slot.day_name} ${slot.time}, ${slot.course_code} ${slot.section}, room ${slot.room}`;
const TYPE_LABEL: Record<string, string> = { ADDED: 'Added', REMOVED: 'Removed', MOVED: 'Moved', ROOM: 'Room changed', SECTION: 'Section changed', SUBJECT: 'Subject changed' };

/** Before Publish: who gets a "Your timetable changed" notice, the "Notify faculty" switch and TEST pushes. */
export function ChangeNoticePanel({ versionId, notify, onNotifyChange, superAdmin = false }: {
  versionId: string; notify: boolean; onNotifyChange: (value: boolean) => void; superAdmin?: boolean;
}) {
  const [preview, setPreview] = useState<Preview>();
  const [error, setError] = useState('');
  const [testMessage, setTestMessage] = useState('');
  const [busy, setBusy] = useState('');
  const [testFaculty, setTestFaculty] = useState<{ id: string; name: string; employee_code: string | null }[]>([]);
  const [chosenFaculty, setChosenFaculty] = useState('');

  useEffect(() => {
    let active = true;
    apiClient.get<Preview>(`/versions/${versionId}/change-preview/`)
      .then(({ data }) => { if (active) { setPreview(data); setError(''); } })
      .catch(reason => { if (active) setError(detail(reason)); });
    if (superAdmin) apiClient.get(`/push/test/faculty/`).then(({ data }) => { if (active) setTestFaculty(data); }).catch(() => undefined);
    return () => { active = false; };
  }, [versionId, superAdmin]);

  async function sendTest(facultyId?: string) {
    setBusy(facultyId ? 'faculty' : 'me'); setTestMessage('');
    try {
      const { data } = await apiClient.post<{ sent: number; failed: number; devices: number }>('/push/test/', facultyId ? { faculty_id: facultyId } : {});
      setTestMessage(`TEST notification: sent to ${data.sent} of ${data.devices} phone${data.devices === 1 ? '' : 's'}${data.failed ? `, ${data.failed} failed` : ''}.`);
    } catch (reason) { setTestMessage(detail(reason)); }
    setBusy('');
  }

  if (error) return <p className="rounded-lg bg-red-50 p-3 text-sm text-red-700" role="alert">Could not load who will be notified: {error}</p>;
  if (!preview) return <p className="text-sm text-slate-500">Checking which faculty will be notified…</p>;

  return <div className="space-y-2 rounded-lg border p-3 text-sm">
    <label className="flex items-center gap-2 font-medium"><input type="checkbox" checked={notify} onChange={event => onNotifyChange(event.target.checked)} />Notify faculty (push to the Android app)</label>
    {!preview.push_configured && <p className="rounded bg-amber-50 p-2 text-amber-900">Push not configured on this server. Publish still works; faculty see their changes in the app&apos;s Updates list (and in email when email is on).</p>}
    {preview.push_test_mode && <p className="rounded bg-amber-50 p-2 text-amber-900">Push test mode: only the test user set on the server gets a push.</p>}
    {preview.first_publish ? <p className="text-slate-600">No previous live version, so no change notification is sent. The usual publish email still goes out.</p>
      : preview.no_faculty_affected ? <p className="text-slate-600">No faculty affected: nobody&apos;s own timetable changes.</p>
        : <details className="rounded bg-slate-50 p-2">
          <summary className="cursor-pointer font-medium">{preview.faculty_count} faculty will be notified{!notify && ' (no push: publishing silently)'}</summary>
          <ul className="mt-2 max-h-72 space-y-1 overflow-auto">
            {preview.faculty.map(person => <li key={person.faculty_id}>
              <details>
                <summary className="cursor-pointer">{person.name} ({person.employee_code}): {person.changes_count} change{person.changes_count === 1 ? '' : 's'} <span className="text-xs text-slate-500">{person.has_app ? 'app installed' : person.has_account ? 'no app, email only' : 'no account'}</span></summary>
                <ul className="ml-5 list-disc text-xs text-slate-700">
                  {person.changes.map((change, index) => <li key={index}><b>{TYPE_LABEL[change.type] ?? change.type}:</b> {change.old ? slotText(change.old) : 'nothing'} <span aria-hidden>→</span><span className="sr-only">to</span> {change.new ? slotText(change.new) : 'nothing'}</li>)}
                </ul>
              </details>
            </li>)}
          </ul>
        </details>}
    {!notify && !preview.first_publish && preview.faculty_count > 0 && <p className="text-slate-600">Publishing silently: no push. Each change is still saved in that faculty member&apos;s Updates list.</p>}
    {preview.skipped_no_code.length > 0 && <p className="text-amber-900">{preview.skipped_no_code.length} faculty skipped, no employee code: {preview.skipped_no_code.map(item => item.name).join(', ')}</p>}
    <div className="flex flex-wrap items-center gap-2 pt-1">
      <Button type="button" variant="outline" size="sm" disabled={!!busy} onClick={() => void sendTest()}>{busy === 'me' ? 'Sending…' : 'Send test to me'}</Button>
      {superAdmin && <>
        <select className="h-8 rounded border px-2 text-sm" aria-label="Faculty for a test notification" value={chosenFaculty} onChange={event => setChosenFaculty(event.target.value)}>
          <option value="">{testFaculty.length ? 'Choose a faculty with the app' : 'No faculty has the app yet'}</option>
          {testFaculty.map(item => <option key={item.id} value={item.id}>{item.name}{item.employee_code ? ` (${item.employee_code})` : ''}</option>)}
        </select>
        <Button type="button" variant="outline" size="sm" disabled={!!busy || !chosenFaculty} onClick={() => void sendTest(chosenFaculty)}>{busy === 'faculty' ? 'Sending…' : 'Send test to a faculty'}</Button>
      </>}
    </div>
    {testMessage && <p className="text-slate-600" role="status">{testMessage}</p>}
  </div>;
}

/** After Publish: how the change notices went. Checks a few times while they are still being sent. */
export function ChangeNoticeResult({ versionId }: { versionId: string }) {
  const [summary, setSummary] = useState<Summary>();
  useEffect(() => {
    let active = true, tries = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = () => apiClient.get<Summary>(`/versions/${versionId}/change-notices/`).then(({ data }) => {
      if (!active) return;
      setSummary(data);
      tries += 1;
      if ((data.push.pending || data.email.pending) && tries < 20) timer = setTimeout(load, 3000);
    }).catch(() => undefined);
    void load();
    return () => { active = false; if (timer) clearTimeout(timer); };
  }, [versionId]);
  if (!summary) return null;
  if (!summary.total) return <p className="text-sm text-slate-600" role="status">No faculty affected, so no change notification was sent.</p>;
  const { push, email } = summary;
  return <p className="rounded-lg bg-slate-50 p-3 text-sm" role="status">
    Change notices for {summary.total} faculty. Push: {push.sent} sent, {push.failed} failed, {push.no_app} no app installed (email only){push.pending ? `, ${push.pending} still sending` : ''}{push.not_configured ? `, ${push.not_configured} not sent (push not configured)` : ''}{push.off ? `, ${push.off} silent` : ''}.
    {(email.sent + email.failed + email.pending) > 0 && ` Email: ${email.sent} sent, ${email.failed} failed${email.pending ? `, ${email.pending} still sending` : ''}.`}
    {push.failed > 0 && ' Failed pushes are tried again after 1, 5, 15 and 60 minutes.'}
  </p>;
}
