'use client';

import { useState } from 'react';
import axios from 'axios';
import { Button } from '@/components/ui/button';
import { apiClient } from '@/lib/api/client';

type Problem = { sheet: string; cell: string; value: string; message: string };
type Clash = { type: string; name: string; day: string; classes: { section: string; cell: string; time: string }[] };
type Report = {
  version_id: string; version_no: number; live_version_no: number; entries: number; library_periods: number;
  problems: Problem[]; clashes: Clash[]; can_publish: boolean; running_temporary_plans: number;
  faculty_to_email: number; email_configured: boolean; email_by_default: boolean;
  diff: { unchanged: number; room_changed: number; removed: number; added: number; sections_changed: string[] };
};

function message(error: unknown) {
  return axios.isAxiosError(error) && error.response?.data?.detail ? String(error.response.data.detail) : 'Request failed. Please try again.';
}

export function SyncFromSheet() {
  const [report, setReport] = useState<Report>();
  const [error, setError] = useState('');
  const [done, setDone] = useState('');
  const [busy, setBusy] = useState('');
  const [emailFaculty, setEmailFaculty] = useState(false);

  async function sync() {
    setBusy('sync'); setError(''); setDone(''); setReport(undefined); setEmailFaculty(false);
    try {
      const { data } = await apiClient.post<Report>('/timetable/sync-sheet/');
      setReport(data); setEmailFaculty(data.email_by_default);
    }
    catch (reason) { setError(message(reason)); }
    setBusy('');
  }

  async function publish() {
    if (!report || !window.confirm(`Publish draft v${report.version_no}? It replaces live v${report.live_version_no}.${emailFaculty ? ` ${report.faculty_to_email} faculty will get an email.` : ''}`)) return;
    setBusy('publish'); setError('');
    try {
      const { data } = await apiClient.post<{ emailing: number }>(`/timetable/sync-sheet/${report.version_id}/publish/`, { email_faculty: emailFaculty });
      setDone(`Version ${report.version_no} is now live.${data.emailing ? ` Sending ${data.emailing} emails; this takes a few minutes.` : ''}`);
      setReport(undefined);
    } catch (reason) { setError(message(reason)); }
    setBusy('');
  }

  async function testEmail() {
    if (!report) return;
    setBusy('test'); setError(''); setDone('');
    try {
      const { data } = await apiClient.post<{ sent_to: string }>(`/timetable/sync-sheet/${report.version_id}/test-email/`);
      setDone(`Test email sent to ${data.sent_to}.`);
    } catch (reason) { setError(message(reason)); }
    setBusy('');
  }

  return <section className="mb-4 space-y-3 rounded-2xl border border-slate-200 bg-white p-4 text-sm">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <p className="text-slate-500">Read the official Google Sheet into a new draft. The live timetable changes only when you publish.</p>
      <Button variant="outline" disabled={!!busy} onClick={sync}>{busy === 'sync' ? 'Syncing…' : 'Sync from Google Sheet'}</Button>
    </div>
    {error && <p className="rounded-lg bg-red-50 p-3 text-red-700" role="alert">{error}</p>}
    {done && <p className="rounded-lg bg-green-50 p-3 text-green-800" role="status">{done}</p>}
    {report && <div className="space-y-3" role="status">
      <p><b>Draft v{report.version_no}</b> compared with live v{report.live_version_no}: {report.entries} classes and {report.library_periods} library periods.</p>
      <p>{report.diff.unchanged} unchanged, {report.diff.room_changed} moved to another room, {report.diff.removed} removed, {report.diff.added} added ({report.diff.sections_changed.length} sections changed).</p>
      {report.diff.sections_changed.length > 0 && <p className="text-slate-500">{report.diff.sections_changed.join(', ')}</p>}
      <p className={report.can_publish ? 'font-medium text-green-800' : 'font-medium text-red-700'}>Cell problems: {report.problems.length}. Clashes: room {report.clashes.filter(item => item.type === 'room').length}, faculty {report.clashes.filter(item => item.type === 'faculty').length}, section {report.clashes.filter(item => item.type === 'section').length}.</p>
      {report.problems.length > 0 && <div className="max-h-64 overflow-auto rounded-lg bg-red-50 p-3 text-red-700">
        <b>{report.problems.length} cell problems</b>
        <ul className="ml-4 list-disc">{report.problems.map((item, index) => <li key={index}>{item.cell && <b>{item.sheet}!{item.cell} </b>}{item.value && `"${item.value}": `}{item.message}</li>)}</ul>
      </div>}
      {report.clashes.length > 0 && <div className="max-h-64 overflow-auto rounded-lg bg-amber-50 p-3 text-amber-900">
        <b>{report.clashes.length} clashes</b>
        <ul className="ml-4 list-disc">{report.clashes.map((clash, index) => <li key={index}>{clash.type} {clash.name}, {clash.day}: {clash.classes.map(item => `${item.section} ${item.time} (${item.cell})`).join(' and ')}</li>)}</ul>
      </div>}
      {report.running_temporary_plans > 0 && <p className="rounded-lg bg-amber-50 p-3 text-amber-900">{report.running_temporary_plans} published training or temporary schedules belong to the live version and will not apply to the new one.</p>}
      {report.email_configured ? <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2"><input type="checkbox" checked={emailFaculty} onChange={event => setEmailFaculty(event.target.checked)} />Email {report.faculty_to_email} faculty on publish</label>
        <Button variant="outline" disabled={!!busy} onClick={testEmail}>{busy === 'test' ? 'Sending…' : 'Send test email to me'}</Button>
      </div> : <p className="text-slate-500">Email is not set up on this server.</p>}
      <div className="flex flex-wrap items-center gap-3">
        <Button disabled={!report.can_publish || !!busy} onClick={publish}>{busy === 'publish' ? 'Publishing…' : 'Publish'}</Button>
        {!report.can_publish && <span className="text-slate-500">Fix the sheet and sync again to publish.</span>}
      </div>
    </div>}
  </section>;
}
