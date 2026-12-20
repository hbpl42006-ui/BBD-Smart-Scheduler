'use client';

import { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import { AdminLayout } from '@/components/layout/AdminLayout';
import { Header } from '@/components/layout/Header';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { apiClient } from '@/lib/api/client';

type Section = { id: string; name: string; year: number; students: number };
type Room = { id: string; code: string; capacity: number };
type Plan = { id: string; title: string; status: string; start_date: string; end_date: string; trainer: string;
  rows: { section: string; shift: string; room: string }[] };
type Options = { can_publish: boolean; sections: Section[]; rooms: Room[]; plans: Plan[]; email_configured?: boolean; email_by_default?: boolean };
type Row = { key: number; section: string; shift: string; room: string };
type Result = { published: boolean; errors: string[]; warnings: string[]; working_days: number; replaced_periods: number; emailing: number };

const newRow = (key: number, shift = 'MORNING'): Row => ({ key, section: '', shift, room: '' });
const field = 'h-10 w-full rounded-lg border border-slate-300 bg-white px-2 text-sm';
const shiftLabel: Record<string, string> = { MORNING: 'Morning 10–1', EVENING: 'Evening 2–5' };
const day = (value: string) => value.split('-').reverse().join('/');

function message(error: unknown) {
  return axios.isAxiosError(error) && error.response?.data?.detail ? String(error.response.data.detail) : 'Request failed. Please try again.';
}

export default function TrainingSchedulesPage() {
  const [options, setOptions] = useState<Options>({ can_publish: false, sections: [], rooms: [], plans: [] });
  const [title, setTitle] = useState('');
  const [trainer, setTrainer] = useState('');
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [rows, setRows] = useState<Row[]>([newRow(1)]);
  const [result, setResult] = useState<Result>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [emailFaculty, setEmailFaculty] = useState(false);

  const load = useCallback(() => apiClient.get<Options>('/training-schedules/').then(response => { setOptions(response.data); setEmailFaculty(!!response.data.email_by_default); }).catch(reason => setError(message(reason))), []);
  useEffect(() => { load(); }, [load]);

  const changeRow = (key: number, patch: Partial<Row>) => { setResult(undefined); setRows(current => current.map(row => row.key === key ? { ...row, ...patch } : row)); };
  const addRow = () => setRows(current => [...current, newRow(Math.max(0, ...current.map(row => row.key)) + 1, current.at(-1)?.shift)]);

  async function submit(action: 'check' | 'publish') {
    if (action === 'publish' && !window.confirm(emailFaculty ? 'Publish this training schedule and email all faculty?' : 'Publish this training schedule?')) return;
    setBusy(true); setError(''); setResult(undefined);
    try {
      const { data } = await apiClient.post<Result>('/training-schedules/', { action, title, trainer, start_date: start, end_date: end, rows, email_faculty: emailFaculty });
      setResult(data);
      if (data.published) { setRows([newRow(1)]); setTitle(''); await load(); }
    } catch (reason) { setError(message(reason)); }
    setBusy(false);
  }

  async function download(plan: Plan, kind: 'pdf' | 'timetables-pdf') {
    try {
      const { data } = await apiClient.get<Blob>(`/training-schedules/${plan.id}/${kind}/`, { responseType: 'blob' });
      const url = URL.createObjectURL(data);
      const link = document.createElement('a');
      link.href = url; link.download = `${plan.title}${kind === 'pdf' ? '' : ' - section timetables'}.pdf`; link.click();
      URL.revokeObjectURL(url);
    } catch (reason) { setError(message(reason)); }
  }

  async function cancel(plan: Plan) {
    if (!window.confirm(`Cancel "${plan.title}"? Regular classes will apply again.`)) return;
    try { await apiClient.post(`/temporary-schedules/${plan.id}/cancel/`); await load(); } catch (reason) { setError(message(reason)); }
  }

  const sectionById = new Map(options.sections.map(section => [section.id, section]));

  return <AdminLayout><Header title="Training Schedules" />
    <main className="space-y-5 p-3 sm:p-5 md:p-8">
      <section className="space-y-4 rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="text-sm font-medium">Training name<Input className="mt-1 h-10" value={title} maxLength={200} placeholder="Technical Training - B.Tech 3rd year" onChange={event => { setTitle(event.target.value); setResult(undefined); }} /></label>
          <label className="text-sm font-medium">Trainer / company<Input className="mt-1 h-10" value={trainer} maxLength={200} placeholder="Learnovate" onChange={event => { setTrainer(event.target.value); setResult(undefined); }} /></label>
          <label className="text-sm font-medium">Start date<Input className="mt-1 h-10" type="date" value={start} onChange={event => { setStart(event.target.value); setResult(undefined); }} /></label>
          <label className="text-sm font-medium">End date<Input className="mt-1 h-10" type="date" value={end} min={start} onChange={event => { setEnd(event.target.value); setResult(undefined); }} /></label>
        </div>
        <div className="space-y-2">
          {rows.map((row, index) => <div key={row.key} className="grid grid-cols-2 gap-2 rounded-xl border border-slate-200 p-2 md:grid-cols-[2rem_1fr_1fr_1fr_auto] md:items-center">
            <span className="hidden text-sm text-slate-500 md:block">{index + 1}</span>
            <select aria-label={`Section, row ${index + 1}`} className={field} value={row.section} onChange={event => changeRow(row.key, { section: event.target.value })}>
              <option value="">Section</option>
              {options.sections.map(section => <option key={section.id} value={section.id}>{section.name} ({section.students} students)</option>)}
            </select>
            <select aria-label={`Shift, row ${index + 1}`} className={field} value={row.shift} onChange={event => changeRow(row.key, { shift: event.target.value })}>
              {Object.entries(shiftLabel).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
            <select aria-label={`Room, row ${index + 1}`} className={field} value={row.room} onChange={event => changeRow(row.key, { room: event.target.value })}>
              <option value="">Room</option>
              {options.rooms.map(room => <option key={room.id} value={room.id}>{room.code} (seats {room.capacity}){room.capacity < (sectionById.get(row.section)?.students ?? 0) ? ' - small' : ''}</option>)}
            </select>
            <Button variant="ghost" disabled={rows.length === 1} onClick={() => { setResult(undefined); setRows(current => current.filter(item => item.key !== row.key)); }}>Remove</Button>
          </div>)}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={addRow}>+ Add section</Button>
          <Button variant="outline" disabled={busy} onClick={() => submit('check')}>{busy ? 'Please wait…' : 'Check clashes'}</Button>
          {options.can_publish && <Button disabled={busy} onClick={() => submit('publish')}>Publish</Button>}
          {options.can_publish && options.email_configured && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={emailFaculty} onChange={event => setEmailFaculty(event.target.checked)} />Email all faculty on publish</label>}
        </div>
        {error && <p className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
        {result && <div className="space-y-2 text-sm" role="status">
          {result.errors.length > 0 ? <div className="rounded-lg bg-red-50 p-3 text-red-700"><b>Fix these before publishing:</b><ul className="ml-4 list-disc">{result.errors.slice(0, 20).map(item => <li key={item}>{item}</li>)}</ul>{result.errors.length > 20 && <p>and {result.errors.length - 20} more.</p>}</div>
            : <p className="rounded-lg bg-green-50 p-3 text-green-800">{result.published ? `Published.${result.emailing ? ` Emailing ${result.emailing} faculty.` : ''}` : 'No clashes.'} {result.working_days} working days; {result.replaced_periods} regular periods are replaced by training.</p>}
          {result.warnings.length > 0 && <ul className="rounded-lg bg-amber-50 p-3 text-amber-800">{result.warnings.map(item => <li key={item}>{item}</li>)}</ul>}
        </div>}
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Saved trainings</h2>
        {!options.plans.length && <p className="text-sm text-slate-500">No training schedule yet.</p>}
        {options.plans.map(plan => <article key={plan.id} className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div><h3 className="font-semibold">{plan.title}</h3><p className="text-sm text-slate-500">{[plan.trainer, `${day(plan.start_date)} to ${day(plan.end_date)}`, plan.status].filter(Boolean).join(' · ')}</p></div>
            <div className="flex flex-wrap gap-2"><Button variant="outline" onClick={() => download(plan, 'pdf')}>Schedule PDF</Button><Button variant="outline" onClick={() => download(plan, 'timetables-pdf')}>Timetables PDF</Button>{options.can_publish && plan.status === 'PUBLISHED' && <Button variant="destructive" onClick={() => cancel(plan)}>Cancel</Button>}</div>
          </div>
          <ul className="mt-2 grid gap-1 text-sm sm:grid-cols-2 lg:grid-cols-3">{plan.rows.map(row => <li key={`${row.shift}-${row.section}`}>{row.section} · {shiftLabel[row.shift]} · Room {row.room}</li>)}</ul>
        </article>)}
      </section>
    </main>
  </AdminLayout>;
}
