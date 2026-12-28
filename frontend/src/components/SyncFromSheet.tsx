'use client';

import { useState } from 'react';
import { BroadcastOptions, broadcastOptions } from '@/lib/api/broadcasts';
import axios from 'axios';
import { Button } from '@/components/ui/button';
import { apiClient } from '@/lib/api/client';
import { ChangeNoticePanel, ChangeNoticeResult } from '@/components/ChangeNoticePanel';

type Problem = { sheet: string; cell: string; value: string; message: string };
type Clash = { type: string; name: string; day: string; classes: { section: string; cell: string; time: string; subject: string; faculty_source: string }[] };
type Mismatch = { section: string; subject: string; database: string[]; sheet: string; status: string; can_apply: boolean };
type Unmatched = { name: string; classes: number; cells: string[]; suggestion: string };
type Change = { section: string; subject: string; from: string[]; to: string[] };
type Combined = { faculty: string; day: string; time: string; subject: string; sections: string[]; cells: string[] };
type UnknownInitial = { initial: string; cells: number; examples: string[] };
type Report = {
  version_id: string; version_no: number; live_version_no: number; entries: number; library_periods: number;
  problems: Problem[]; clashes: Clash[]; can_publish: boolean; mismatches: Mismatch[]; unmatched_faculty: Unmatched[]; external_trainers: { name: string; classes: number }[]; running_temporary_plans: number;
  faculty_to_email: number; email_configured: boolean; email_by_default: boolean;
  combined_classes?: Combined[]; unknown_initials?: UnknownInitial[];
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
  const [notifyFaculty, setNotifyFaculty] = useState(true);
  const [published, setPublished] = useState('');
  const [changes, setChanges] = useState<Change[]>();
  const [everyone, setEveryone] = useState(true);
  const [chosen, setChosen] = useState<string[]>([]);
  const [search, setSearch] = useState('');
  const [people, setPeople] = useState<BroadcastOptions['faculty']>([]);
  const count = emailFaculty ? (everyone ? report?.faculty_to_email ?? 0 : chosen.length) : 0;
  const shown = people.filter(item => `${item.name} ${item.employee_code} ${item.department}`.toLowerCase().includes(search.toLowerCase()));
  const toggle = (id: string) => setChosen(list => list.includes(id) ? list.filter(item => item !== id) : [...list, id]);

  async function sync() {
    setBusy('sync'); setError(''); setDone(''); setReport(undefined); setChanges(undefined); setEmailFaculty(false); setNotifyFaculty(true); setPublished(''); setEveryone(true); setChosen([]);
    broadcastOptions().then(options => setPeople(options.faculty)).catch(() => undefined);
    try {
      const { data } = await apiClient.post<Report>('/timetable/sync-sheet/');
      setReport(data); setEmailFaculty(data.email_by_default);
    }
    catch (reason) { setError(message(reason)); }
    setBusy('');
  }

  async function publish() {
    if (emailFaculty && !everyone && chosen.length === 0) { setError('Select at least one faculty to email, or choose All faculty.'); return; }
    if (!report || !window.confirm(`Publish draft v${report.version_no}? It replaces live v${report.live_version_no}.${emailFaculty ? ` ${count} faculty will get an email.` : ' No email will be sent.'}${notifyFaculty ? ' Faculty whose timetable changed get a push.' : ' No push (silent).'}`)) return;
    setBusy('publish'); setError('');
    try {
      const { data } = await apiClient.post<{ emailing: number }>(`/timetable/sync-sheet/${report.version_id}/publish/`, { email_faculty: emailFaculty, notify_faculty: notifyFaculty, ...(emailFaculty && !everyone ? { faculty_ids: chosen } : {}) });
      setDone(`Version ${report.version_no} is now live.${data.emailing ? ` Sending ${data.emailing} emails; this takes a few minutes.` : ''}`);
      setPublished(report.version_id);
      setReport(undefined);
    } catch (reason) { setError(message(reason)); }
    setBusy('');
  }

  async function updateOfferings(confirmed: boolean) {
    if (!report) return;
    setBusy('offerings'); setError(''); setDone('');
    try {
      const { data } = await apiClient.post<{ applied: boolean; changes: Change[]; updated?: number; backup?: string }>(`/timetable/sync-sheet/${report.version_id}/apply-offering-faculty/`, { confirmed });
      if (data.applied) {
        setChanges(undefined);
        setDone(`Course Offerings updated: ${data.updated ?? 0}. Database backup: ${data.backup || 'not needed'}. Sync again to see the new report.`);
      } else setChanges(data.changes);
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
    {published && <ChangeNoticeResult versionId={published} />}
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
        <ul className="ml-4 list-disc">{report.clashes.map((clash, index) => <li key={index}>{clash.type} {clash.name}, {clash.day}: {clash.classes.map(item => `${item.section} ${item.subject} ${item.time} (${item.cell}, faculty from ${item.faculty_source})`).join(' and ')}</li>)}</ul>
      </div>}
      {(report.unknown_initials?.length ?? 0) > 0 && <div className="rounded-lg bg-red-50 p-3 text-red-700">
        <b>Initials not found in the Faculty table: {report.unknown_initials!.length}</b> (those cells get no faculty; nobody is guessed from the course list)
        <ul className="ml-4 list-disc">{report.unknown_initials!.map(item => <li key={item.initial}>initial not found: <b>{item.initial}</b> in {item.cells} cell{item.cells === 1 ? '' : 's'} ({item.examples.join(', ')}). Add these initials to the right Faculty record, or fix the sheet.</li>)}</ul>
      </div>}
      {(report.combined_classes?.length ?? 0) > 0 && <details className="rounded-lg bg-green-50 p-3 text-green-900">
        <summary className="cursor-pointer"><b>{report.combined_classes!.length} combined classes</b> (same faculty, same subject, several sections in one slot): allowed, counted once in workload</summary>
        <ul className="ml-4 mt-1 list-disc">{report.combined_classes!.map((item, index) => <li key={index}>{item.faculty}: {item.subject}, {item.day} {item.time}, sections {item.sections.join(', ')}</li>)}</ul>
      </details>}
      {report.external_trainers.length > 0 && <p className="text-slate-600">External trainers: {report.external_trainers.map(item => `${item.name.split(' ')[0]} (${item.classes} classes)`).join(', ')}</p>}
      {report.unmatched_faculty.length > 0 && <div className="max-h-48 overflow-auto rounded-lg bg-amber-50 p-3 text-amber-900">
        <b>{report.unmatched_faculty.length} faculty names in the sheet are not in the Faculty table</b> (those classes have no faculty in the draft; nobody is guessed)
        <ul className="ml-4 list-disc">{report.unmatched_faculty.map(item => <li key={item.name}>{item.name}: {item.classes} classes ({item.cells.join(', ')}){item.suggestion ? <> – maybe <b>{item.suggestion}</b>? Fix the spelling in the sheet or the Faculty table.</> : <> – Not in Faculty table, add this faculty.</>}</li>)}</ul>
      </div>}
      {report.mismatches.length > 0 && <div className="space-y-2 rounded-lg bg-amber-50 p-3 text-amber-900">
        <b>Course Offering mismatch: {report.mismatches.length}</b> (the draft uses the sheet&apos;s faculty; the stored Course Offering says something else)
        <div className="max-h-64 overflow-auto"><table className="w-full text-left text-xs"><thead><tr><th className="p-1">Section</th><th className="p-1">Subject</th><th className="p-1">Database faculty</th><th className="p-1">Sheet faculty</th></tr></thead>
          <tbody>{report.mismatches.map((item, index) => <tr key={index} className="border-t border-amber-200"><td className="p-1">{item.section}</td><td className="p-1">{item.subject}</td><td className="p-1">{item.database.join(', ') || '(none)'}</td><td className="p-1">{item.sheet}{item.status === 'external' && ' (external trainer)'}{item.status === 'unknown' && ' (not in Faculty table, will be unassigned)'}</td></tr>)}</tbody></table></div>
        {!changes && <Button variant="outline" disabled={!!busy} onClick={() => updateOfferings(false)}>{busy === 'offerings' ? 'Checking…' : 'Update Course Offering faculty from the sheet'}</Button>}
        {changes && <div className="space-y-2 rounded-lg border border-amber-300 bg-white p-3">
          {changes.length === 0 ? <p>Nothing to change.</p> : <>
            <p><b>{changes.length} Course Offerings will change.</b> A database backup is taken first. The live timetable is not touched.</p>
            <ul className="max-h-48 list-disc overflow-auto pl-5 text-xs">{changes.map((item, index) => <li key={index}>{item.section} {item.subject}: {item.from.join(', ') || '(none)'} → {item.to.join(', ') || '(none)'}</li>)}</ul>
            <div className="flex gap-2"><Button disabled={!!busy} onClick={() => updateOfferings(true)}>{busy === 'offerings' ? 'Updating…' : 'Confirm and update'}</Button><Button variant="outline" disabled={!!busy} onClick={() => setChanges(undefined)}>Cancel</Button></div></>}
        </div>}
      </div>}
      {report.running_temporary_plans > 0 && <p className="rounded-lg bg-amber-50 p-3 text-amber-900">{report.running_temporary_plans} published training or temporary schedules belong to the live version and will not apply to the new one.</p>}
      {report.email_configured ? <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2"><input type="checkbox" checked={emailFaculty} onChange={event => setEmailFaculty(event.target.checked)} />Email faculty on publish</label>
        <Button variant="outline" disabled={!!busy} onClick={testEmail}>{busy === 'test' ? 'Sending…' : 'Send test email to me'}</Button>
      </div> : <p className="text-slate-500">Email is not set up on this server.</p>}
      {report.email_configured && emailFaculty && <div className="space-y-2 rounded-lg border p-3">
        <div className="flex flex-wrap gap-4">
          <label className="flex items-center gap-2"><input type="radio" name="mail-scope" checked={everyone} onChange={() => setEveryone(true)} />All faculty ({report.faculty_to_email})</label>
          <label className="flex items-center gap-2"><input type="radio" name="mail-scope" checked={!everyone} onChange={() => setEveryone(false)} />Only selected faculty</label>
        </div>
        {!everyone && <>
          <input className="h-10 w-full rounded-lg border border-slate-300 px-3" placeholder="Search by name, employee code or department" value={search} onChange={event => setSearch(event.target.value)} />
          <div className="grid max-h-60 gap-1 overflow-y-auto sm:grid-cols-2">
            {shown.map(item => <label key={item.id} className={`flex items-center gap-2 ${item.has_email ? '' : 'text-slate-400'}`}><input type="checkbox" disabled={!item.has_email} checked={chosen.includes(item.id)} onChange={() => toggle(item.id)} />{item.name}{item.employee_code ? ` (${item.employee_code})` : ''}{!item.has_email && ' – no email'}</label>)}
          </div>
          <p className="text-xs text-slate-500">{chosen.length} selected</p>
        </>}
      </div>}
      <ChangeNoticePanel versionId={report.version_id} notify={notifyFaculty} onNotifyChange={setNotifyFaculty} superAdmin />
      <div className="flex flex-wrap items-center gap-3">
        <Button disabled={!report.can_publish || !!busy} onClick={publish}>{busy === 'publish' ? 'Publishing…' : 'Publish'}</Button>
        {!report.can_publish && <span className="text-slate-500">Fix the sheet and sync again to publish.</span>}
      </div>
    </div>}
  </section>;
}
