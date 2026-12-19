'use client';

import { FormEvent, useCallback, useEffect, useState } from 'react';
import { AdminLayout } from '@/components/layout/AdminLayout';
import { Header } from '@/components/layout/Header';
import { Card, CardContent } from '@/components/ui/card';
import { apiClient } from '@/lib/api/client';
import { me } from '@/lib/api/auth';

type FacultyOption = { id: string; name: string; employee_code?: string | null; max_daily_minutes?: number; max_consecutive_minutes?: number };
type Workload = { lecture_minutes: number; practical_minutes: number; other_teaching_minutes: number; total_daily_minutes: number; maximum_uninterrupted_minutes: number };
type Event = { id: string; from_status: string; to_status: string; actor_name: string; remarks: string; created_at: string };
type OverrideRequest = {
  id: string; faculty_id: string; faculty_name: string; employee_code?: string | null;
  version_id: string; version_no: number; version_status: string; weekday: number; weekday_name: string;
  normal_daily_limit_minutes: number; requested_daily_limit_minutes: number; justification: string;
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | 'REVOKED'; requested_by: string; requested_by_name: string;
  requested_at: string; decided_at?: string | null; decision_remarks: string; workload: Workload; updated_at: string; history?: Event[];
};
type PolicyData = { max_daily_minutes: number; max_consecutive_minutes: number; faculty: FacultyOption[] };
type User = { id: string; role: string };

const DEFAULT_VERSION = 'b97544f8-ff6c-4082-871b-9c8ac09a3c67';
const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday'];
const adminRoles = ['SUPER_ADMIN', 'ACADEMIC_ADMIN', 'TIMETABLE_COORDINATOR'];

export default function FacultyWorkloadPoliciesPage() {
  const [user, setUser] = useState<User | null>(null);
  const [policy, setPolicy] = useState<PolicyData | null>(null);
  const [requests, setRequests] = useState<OverrideRequest[]>([]);
  const [ownFacultyId, setOwnFacultyId] = useState('');
  const [message, setMessage] = useState('Loading workload approvals…');
  const [busy, setBusy] = useState(false);
  const [detailId, setDetailId] = useState('');
  const [form, setForm] = useState({ version_id: DEFAULT_VERSION, faculty_id: '', weekday: '0', requested_daily_limit_minutes: '360', justification: '' });
  const allowed = Boolean(user && (adminRoles.includes(user.role) || user.role === 'FACULTY'));
  const isAdmin = Boolean(user && adminRoles.includes(user.role));

  const refresh = useCallback(async (admin: boolean) => {
    const requestResponse = await apiClient.get<OverrideRequest[]>('/faculty-workload-overrides/');
    setRequests(requestResponse.data);
    if (admin) {
      const policyResponse = await apiClient.get<PolicyData>('/faculty-workload-policy/');
      setPolicy(policyResponse.data);
    }
  }, []);

  useEffect(() => {
    me().then(async (current) => {
      setUser(current as User);
      if (!adminRoles.includes(current.role) && current.role !== 'FACULTY') {
        setMessage('You do not have permission to manage workload exception requests.');
        return;
      }
      try {
        if (current.role === 'FACULTY') {
          const profile = await apiClient.get<{ faculty?: { id: string } }>('/faculty-workload/me/');
          const id = profile.data.faculty?.id || '';
          setOwnFacultyId(id);
          setForm((previous) => ({ ...previous, faculty_id: id }));
        }
        await refresh(adminRoles.includes(current.role));
        setMessage('');
      } catch {
        setMessage('Unable to load workload approval data.');
      }
    }).catch(() => setMessage('Unable to verify your account.'));
  }, [refresh]);

  async function submitRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setMessage('Submitting request…');
    try {
      await apiClient.post('/faculty-workload-overrides/', {
        ...form, faculty_id: isAdmin ? form.faculty_id : ownFacultyId,
        weekday: Number(form.weekday), requested_daily_limit_minutes: Number(form.requested_daily_limit_minutes),
      });
      await refresh(isAdmin);
      setForm((previous) => ({ ...previous, justification: '' }));
      setMessage('Request recorded as PENDING. The normal 300-minute limit remains in force until approval.');
    } catch (error) {
      const detail = (error as { response?: { data?: { detail?: string } } }).response?.data?.detail;
      setMessage(detail || 'Could not submit the request.');
    } finally { setBusy(false); }
  }

  async function decide(item: OverrideRequest, action: 'approve' | 'reject' | 'revoke') {
    const prompt = action === 'approve' ? 'Optional approval remarks:' : `Required reason to ${action} this request:`;
    const remarks = window.prompt(prompt, '');
    if (remarks === null) return;
    if (action !== 'approve' && remarks.trim().length < 10) { setMessage('Please provide at least 10 characters of decision remarks.'); return; }
    setBusy(true);
    try {
      await apiClient.post(`/faculty-workload-overrides/${item.id}/${action}/`, { remarks });
      await refresh(isAdmin); setMessage(`Request ${action}d successfully.`);
    } catch (error) {
      const detail = (error as { response?: { data?: { detail?: string } } }).response?.data?.detail;
      setMessage(detail || `Could not ${action} the request.`);
    } finally { setBusy(false); }
  }

  async function showDetails(id: string) {
    if (detailId === id) { setDetailId(''); return; }
    try {
      const response = await apiClient.get<OverrideRequest>(`/faculty-workload-overrides/${id}/history/`);
      setRequests((previous) => previous.map((item) => item.id === id ? response.data : item));
      setDetailId(id);
    } catch { setMessage('Unable to load request history.'); }
  }

  return <AdminLayout><Header title="Faculty Workload Approvals"/><main className="space-y-5 p-3 sm:p-5 md:p-8">
    <div><h1 className="text-2xl font-semibold">Faculty workload exceptions</h1>
      <p className="mt-1 text-sm text-slate-600">Default: 300 teaching minutes/day. Approved exceptions are limited to the selected draft version and weekday; the 180-minute uninterrupted cap is never overridden.</p></div>
    {message && <p role="status" className="rounded-md bg-slate-50 p-3 text-sm text-slate-700">{message}</p>}
    {allowed && <Card><CardContent className="p-5">
      <h2 className="font-semibold">Request a daily limit exception</h2>
      <form onSubmit={submitRequest} className="mt-4 grid gap-3 md:grid-cols-2">
        <label className="text-sm">Draft version UUID<input required value={form.version_id} onChange={(e) => setForm({ ...form, version_id: e.target.value.trim() })} className="mt-1 w-full rounded border p-2 font-mono text-xs" placeholder="Timetable version UUID"/></label>
        {isAdmin ? <label className="text-sm">Faculty<select required value={form.faculty_id} onChange={(e) => setForm({ ...form, faculty_id: e.target.value })} className="mt-1 w-full rounded border p-2"><option value="">Select faculty</option>{policy?.faculty.map((faculty) => <option key={faculty.id} value={faculty.id}>{faculty.name}{faculty.employee_code ? ` · ${faculty.employee_code}` : ''}</option>)}</select></label> : <p className="self-end text-sm">Requesting for your linked faculty profile: {ownFacultyId || 'loading…'}</p>}
        <label className="text-sm">Weekday<select value={form.weekday} onChange={(e) => setForm({ ...form, weekday: e.target.value })} className="mt-1 w-full rounded border p-2">{DAYS.map((day, index) => <option key={day} value={index}>{day}</option>)}</select></label>
        <label className="text-sm">Requested daily cap (301–360 minutes)<input type="number" min={301} max={360} required value={form.requested_daily_limit_minutes} onChange={(e) => setForm({ ...form, requested_daily_limit_minutes: e.target.value })} className="mt-1 w-full rounded border p-2"/></label>
        <label className="text-sm md:col-span-2">Academic justification<textarea required minLength={20} value={form.justification} onChange={(e) => setForm({ ...form, justification: e.target.value })} className="mt-1 min-h-24 w-full rounded border p-2" placeholder="Explain the academic reason and supporting context (at least 20 characters)."/></label>
        <button disabled={busy || !allowed} className="w-fit rounded bg-blue-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">Submit pending request</button>
      </form>
    </CardContent></Card>}
    {allowed && <Card><CardContent className="overflow-x-auto p-5">
      <h2 className="mb-3 font-semibold">Requests and approval history</h2>
      {!requests.length ? <p className="text-sm text-slate-600">No workload exception requests.</p> : <table className="w-full min-w-[1050px] text-left text-sm"><thead><tr className="border-b"><th className="p-2">Faculty</th><th>Version / day</th><th>Cap</th><th>Current load</th><th>Status</th><th>Justification / decision</th><th>Actions</th></tr></thead><tbody>
        {requests.map((item) => <tr key={item.id} className="border-b align-top"><td className="p-2">{item.faculty_name}<div className="text-xs text-slate-500">{item.employee_code || item.faculty_id}</div></td><td>v{item.version_no} · {item.version_status}<div>{item.weekday_name}</div></td><td>{item.normal_daily_limit_minutes} → {item.requested_daily_limit_minutes} min</td><td>{item.workload.total_daily_minutes} min<div className="text-xs text-slate-500">L {item.workload.lecture_minutes} / P {item.workload.practical_minutes} · continuous {item.workload.maximum_uninterrupted_minutes} min</div></td><td><span className="rounded bg-slate-100 px-2 py-1">{item.status}</span></td><td className="max-w-64 whitespace-normal">{item.justification}{item.decision_remarks && <div className="mt-1 text-xs text-slate-500">{item.decision_remarks}</div>}</td><td><div className="flex flex-wrap gap-1"><button className="rounded border px-2 py-1" onClick={() => void showDetails(item.id)}>Details / history</button>{isAdmin && item.status === 'PENDING' && <><button disabled={busy} className="rounded bg-emerald-700 px-2 py-1 text-white" onClick={() => void decide(item, 'approve')}>Approve</button><button disabled={busy} className="rounded border border-red-300 px-2 py-1 text-red-700" onClick={() => void decide(item, 'reject')}>Reject</button></>}{isAdmin && item.status === 'APPROVED' && <button disabled={busy} className="rounded border border-red-300 px-2 py-1 text-red-700" onClick={() => void decide(item, 'revoke')}>Revoke</button>}</div>
          {detailId === item.id && <div className="mt-2 min-w-64 text-xs">{item.history?.map((event) => <div key={event.id} className="border-l-2 border-slate-300 py-1 pl-2"><b>{event.from_status || 'NEW'} → {event.to_status}</b> · {event.actor_name}<div>{event.remarks}</div><time>{new Date(event.created_at).toLocaleString()}</time></div>)}</div>}</td></tr>)}
      </tbody></table>}
      <p className="mt-3 text-xs text-amber-800">Pending, rejected, and revoked requests do not increase capacity. Approval is blocked if the version is no longer a draft, the timetable changed after request, or the requester is attempting self-approval.</p>
    </CardContent></Card>}
  </main></AdminLayout>;
}
