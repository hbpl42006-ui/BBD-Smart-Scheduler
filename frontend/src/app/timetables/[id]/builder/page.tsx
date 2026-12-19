'use client';
/* eslint-disable @typescript-eslint/no-explicit-any, react-hooks/set-state-in-effect */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useParams, useSearchParams } from 'next/navigation';
import Link from 'next/link';
import { AdminLayout } from '@/components/layout/AdminLayout';
import { Header } from '@/components/layout/Header';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { me } from '@/lib/api/auth';
import { schedulingApi, Version, ScheduleEntry, SourceReservation, TimeSlot, ValidationResult, Conflict } from '@/lib/api/scheduling';
import { TimetableGrid, ValidationPanel, fetchOptions } from '@/components/scheduling';
import { TimetableImportDialog } from '@/components/TimetableImportDialog';
import { canEditSchedule, Role } from '@/lib/permissions';

type Opt = { id: string; name?: string; label?: string; initials?: string; program_name?: string; program?: string; semester_name?: string; course_code?: string; course_name?: string; code?: string; section_id?: string; year?: number; allowed_year?: number | null; reserved_program_name?: string | null; reserved_year?: number | null; exclusive_reservation?: boolean };
type Assignment = { faculty_id: string; role: string };
type ApiError = { response?: { data?: { detail?: string; conflicts?: { message?: string; detail?: string; type?: string }[] } } };

export default function Page() {
  const { id } = useParams<{ id: string }>();
  const query = useSearchParams();
  const versionParam = query.get('version');
  const [role, setRole] = useState<Role>();
  const [versions, setVersions] = useState<Version[]>([]);
  const [version, setVersion] = useState<Version | null>(null);
  const [slots, setSlots] = useState<TimeSlot[]>([]);
  const [entries, setEntries] = useState<ScheduleEntry[]>([]);
  const [reservations, setReservations] = useState<SourceReservation[]>([]);
  const [sections, setSections] = useState<Opt[]>([]);
  const [courses, setCourses] = useState<Opt[]>([]);
  const [faculty, setFaculty] = useState<Opt[]>([]);
  const [rooms, setRooms] = useState<Opt[]>([]);
  const [section, setSection] = useState('');
  const [error, setError] = useState('');
  const [entryError, setEntryError] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [validating, setValidating] = useState(false);
  const [result, setResult] = useState<ValidationResult | null>(null);
  const [selected, setSelected] = useState<ScheduleEntry | null>(null);
  const [cell, setCell] = useState<{ day: number; slot: TimeSlot } | null>(null);
  const [targetEntryId, setTargetEntryId] = useState<string>();
  const [form, setForm] = useState<Record<string, any>>({ entry_type: 'LECTURE', block_length: 1, faculty_assignments: [] });
  const entryRequest = useRef(0);
  const editable = version?.status === 'DRAFT' && canEditSchedule(role);

  const refreshEntries = useCallback(async (v: Version, selectedSection = section) => {
    const request = ++entryRequest.current;
    const next = await schedulingApi.sectionTimetable(v.id, selectedSection || undefined);
    if (request === entryRequest.current) setEntries(next);
  }, [section]);
  const load = async (v: Version) => {
    setVersion(v); setLoading(true); setError('');
    try {
      const [timeSlots, allSections] = await Promise.all([fetchOptions('/time-slots/'), fetchOptions('/sections/')]);
      setSlots(timeSlots); setSections(allSections); setCourses([]); setFaculty([]); setRooms([]);
    } catch { setError('Unable to load builder data.'); }
    finally { setLoading(false); }
  };

  useEffect(() => {
    let live = true;
    Promise.all([me(), schedulingApi.listVersions(id)]).then(([user, list]) => {
      if (!live) return;
      setRole(user.role as Role); setVersions(list);
      const chosen = list.find(item => item.id === versionParam) || list[0];
      if (chosen) void load(chosen);
    }).catch(() => setError('Unable to load timetable.'));
    return () => { live = false; };
  }, [id, versionParam]);

  useEffect(() => {
    if (!version) return;
    void refreshEntries(version);
    schedulingApi.sourceReservations(version.id).then(setReservations).catch(() => setReservations([]));
    if (!section) { setCourses([]); return; }
    fetchOptions(`/course-offerings/?section=${encodeURIComponent(section)}`).then(setCourses).catch(() => setCourses([]));
  }, [section, version, refreshEntries]);

  useEffect(() => {
    if (!targetEntryId || !entries.some(item => item.id === targetEntryId)) return;
    const frame = requestAnimationFrame(() => document.getElementById(`schedule-entry-${targetEntryId}`)?.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'center' }));
    const timeout = window.setTimeout(() => setTargetEntryId(undefined), 3500);
    return () => { cancelAnimationFrame(frame); window.clearTimeout(timeout); };
  }, [targetEntryId, entries]);

  const validate = async () => {
    if (!version || validating) return;
    setValidating(true); setError(''); setResult(null);
    try { setResult(await schedulingApi.validate(version.id)); }
    catch (e) { const data = (e as ApiError).response?.data; setError(data?.detail || data?.conflicts?.map(item => item.message || item.detail || item.type).join(' ') || 'Unable to validate timetable.'); }
    finally { setValidating(false); }
  };
  const open = async (day: number, slot: TimeSlot) => {
    if (!faculty.length) fetchOptions('/faculty/').then(setFaculty).catch(() => undefined);
    setRooms([]); if (section) fetchOptions(`/rooms/?section=${section}`).then(setRooms).catch(() => undefined);
    setSelected(null); setCell({ day, slot }); setEntryError('');
    setForm({ entry_type: 'LECTURE', block_length: 1, weekday: day, start_slot: slot.id, section, faculty_assignments: [] });
  };
  const edit = async (entry: ScheduleEntry) => {
    if (!faculty.length) fetchOptions('/faculty/').then(setFaculty).catch(() => undefined);
    setRooms([]); if (entry.section) fetchOptions(`/rooms/?section=${entry.section}`).then(setRooms).catch(() => undefined);
    setSelected(entry); setCell({ day: entry.weekday, slot: slots.find(item => item.id === entry.start_slot) || slots[0] });
    setEntryError(''); setForm({ ...entry, faculty_assignments: (entry as any).faculty_assignments || [] });
  };
  const close = () => { setCell(null); setSelected(null); setEntryError(''); };
  const save = async () => {
    if (!version || saving) return;
    setSaving(true); setEntryError('');
    try {
      const payload = { ...form, section: form.section || section, faculty_assignments: form.faculty_assignments, faculty_ids: (form.faculty_assignments || []).map((assignment: Assignment) => assignment.faculty_id) };
      const checked = await schedulingApi.validateEntry(version.id, payload);
      if (!checked.valid) { setEntryError(checked.conflicts?.map(item => item.message).join(' ') || 'The entry failed validation.'); return; }
      if (selected) await schedulingApi.updateEntry(version.id, selected.id, payload);
      else await schedulingApi.createEntry(version.id, payload);
      close(); await refreshEntries(version);
    } catch (e) { const data = (e as ApiError).response?.data; setEntryError(data?.detail || data?.conflicts?.map(item => item.message || item.detail || item.type).join(' ') || 'Unable to save entry.'); }
    finally { setSaving(false); }
  };
  const remove = async () => {
    if (!version || !selected || !window.confirm('Delete this entry?')) return;
    await schedulingApi.deleteEntry(version.id, selected.id); close(); await refreshEntries(version);
  };
  const navigateConflict = (conflict: Conflict) => {
    const entryId = conflict.entry_id || conflict.conflicting_entry_id;
    if (conflict.section_id && conflict.section_id !== section) setSection(conflict.section_id);
    if (entryId) setTargetEntryId(entryId);
  };

  if (role === 'FACULTY') return <AdminLayout><Header title="Timetable Builder" /><main className="p-6">Your role cannot access the Builder.</main></AdminLayout>;
  return <AdminLayout><Header title="Timetable Builder" /><main className="p-3 sm:p-5 md:p-8">
    <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:justify-between"><div><h1 className="text-xl sm:text-2xl font-semibold">Timetable Builder</h1><p className="text-sm text-slate-500">Select a section to edit the weekly schedule.</p></div><div className="flex gap-2"><Link href={`/timetables/${id}/versions`}><Button variant="outline">Versions</Button></Link>{editable && version && <TimetableImportDialog versionId={version.id} onComplete={() => refreshEntries(version)} />}<Button onClick={validate} disabled={!version || validating}>{validating ? 'Validating...' : 'Validate Timetable'}</Button></div></div>
    {error && <p className="mb-3 rounded bg-red-50 p-3 text-red-700">{error}</p>}
    <Card className="mb-4"><CardContent className="flex flex-wrap gap-4 pt-5"><label>Version<select className="ml-2 rounded border p-2" value={version?.id || ''} onChange={event => { const chosen = versions.find(item => item.id === event.target.value); if (chosen) void load(chosen); }}>{versions.map(item => <option key={item.id} value={item.id}>v{item.version_no} · {item.status}</option>)}</select></label><label>Section<select className="ml-2 w-full sm:min-w-64 rounded border p-2" value={section} onChange={event => setSection(event.target.value)}><option value="">Select section</option>{sections.map(item => <option key={item.id} value={item.id}>{item.program_name || 'Program'} · {item.semester_name || 'Semester'} · {item.name || item.label || item.id}</option>)}</select></label>{version?.status !== 'DRAFT' && <span className="rounded bg-amber-100 px-2 py-2 text-sm">Read Only</span>}</CardContent></Card>
    {loading ? <p>Loading builder data...</p> : !section ? <Card><CardContent className="p-10 text-center text-slate-500">Choose a section to display its timetable.</CardContent></Card> : <Card><CardHeader><CardTitle>Weekly schedule</CardTitle></CardHeader><CardContent><TimetableGrid slots={slots} entries={entries} reservations={reservations.filter(item => item.section_id === section)} readOnly={!editable} onCellClick={editable ? open : undefined} onEntryClick={edit} highlightedEntryId={targetEntryId} /></CardContent></Card>}
    {result && <ValidationPanel result={result} onClose={() => setResult(null)} onNavigateConflict={navigateConflict} />}
    {cell && editable && <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4"><Card className="max-h-[90vh] w-full max-w-xl overflow-auto"><CardHeader><CardTitle>{selected ? 'Edit Schedule Entry' : 'Add Schedule Entry'}</CardTitle></CardHeader><CardContent className="space-y-3">{entryError && <p className="rounded bg-red-50 p-3 text-sm text-red-700">{entryError}</p>}<label className="block">Course<select className="mt-1 w-full rounded border p-2" value={form.course_offering || ''} onChange={event => setForm({ ...form, course_offering: event.target.value })}><option value="">Select course</option>{courses.filter(item => !item.section_id || item.section_id === section).map(item => <option key={item.id} value={item.id}>{item.course_code || item.code || item.id} - {item.course_name || item.name || ''}</option>)}</select></label><label className="block">Room<select className="mt-1 w-full rounded border p-2" value={form.room || ''} onChange={event => setForm({ ...form, room: event.target.value })}><option value="">Select room</option>{rooms.map(item => <option key={item.id} value={item.id}>{item.code || item.id}</option>)}</select></label><label className="block">Block length<input className="mt-1 w-full rounded border p-2" type="number" min="1" value={form.block_length || 1} onChange={event => setForm({ ...form, block_length: Number(event.target.value) })} /></label><p className="font-medium">Faculty assignments</p>{(form.faculty_assignments || []).map((assignment: Assignment, index: number) => <div className="flex gap-2" key={index}><select className="flex-1 rounded border p-2" value={assignment.faculty_id} onChange={event => { const next = [...form.faculty_assignments]; next[index] = { ...assignment, faculty_id: event.target.value }; setForm({ ...form, faculty_assignments: next }); }}><option value="">Select faculty</option>{faculty.map(item => <option key={item.id} value={item.id}>{item.name || item.initials || item.id}</option>)}</select><select className="rounded border p-2" value={assignment.role} onChange={event => { const next = [...form.faculty_assignments]; next[index] = { ...assignment, role: event.target.value }; setForm({ ...form, faculty_assignments: next }); }}><option>PRIMARY</option><option>CO_FACULTY</option><option>ASSISTANT</option></select><Button variant="outline" onClick={() => setForm({ ...form, faculty_assignments: form.faculty_assignments.filter((_: Assignment, itemIndex: number) => itemIndex !== index) })}>Remove</Button></div>)}<Button variant="outline" onClick={() => setForm({ ...form, faculty_assignments: [...(form.faculty_assignments || []), { faculty_id: '', role: 'PRIMARY' }] })}>Add Faculty</Button><div className="flex justify-end gap-2"><Button variant="outline" onClick={close}>Cancel</Button>{selected && <Button variant="outline" onClick={remove}>Delete</Button>}<Button onClick={save} disabled={saving}>{saving ? 'Saving...' : 'Save Entry'}</Button></div></CardContent></Card></div>}
  </main></AdminLayout>;
}
