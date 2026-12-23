'use client';

/* eslint-disable react-hooks/set-state-in-effect */
import { useEffect, useState } from 'react';
import { Plus } from 'lucide-react';
import { AdminLayout } from '@/components/layout/AdminLayout';
import { Header } from '@/components/layout/Header';
import { PageHeader } from '@/components/PageHeader';
import { ImportExportActions } from '@/components/ImportExportActions';
import { Card, CardContent } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { clearListCache, create, listAll, type Entity } from '@/lib/api/resources';
import { me } from '@/lib/api/auth';
import { canCreate, canImport, type Role } from '@/lib/permissions';
import { formatRange, formatTime, localizeTimes } from '@/lib/time';

type Slot = Entity & { template?: string; template_name?: string; label?: string; start_time?: string; end_time?: string; order?: number; is_break?: boolean };
type Template = Entity & { name?: string };
type SlotForm = { label: string; start_time: string; end_time: string; order: number; is_break: boolean; template: string };
const emptyForm: SlotForm = { label: '', start_time: '', end_time: '', order: 1, is_break: false, template: '' };

export default function Page() {
  const [items, setItems] = useState<Slot[]>([]);
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [role, setRole] = useState<Role>();
  const [templates, setTemplates] = useState<Template[]>([]);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [form, setForm] = useState<SlotForm>(emptyForm);
  const [saving, setSaving] = useState(false);
  const load = () => { setLoading(true); setError(''); listAll<Slot>('time-slots', search ? { search } : {}).then(setItems).catch(() => setError('Could not load time slots.')).finally(() => setLoading(false)); };
  const refresh = () => { clearListCache('time-slots'); load(); };
  useEffect(() => { void load(); void me().then((user) => setRole(user.role as Role)).catch(() => setRole(undefined)); }, [search]);
  const openCreate = async () => { setError(''); try { setTemplates(await listAll<Template>('time-slot-templates')); setForm(emptyForm); setDialogOpen(true); } catch { setError('Could not load time slot templates.'); } };
  const save = async (event: React.FormEvent) => { event.preventDefault(); setSaving(true); setError(''); try { await create<Slot>('time-slots', form); setDialogOpen(false); setForm(emptyForm); refresh(); } catch { setError('Could not create time slot.'); } finally { setSaving(false); } };

  return <AdminLayout>
    <Header title="Time Slots" />
    <main className="mx-auto w-full max-w-[1500px] p-3 sm:p-5 md:p-8">
      <PageHeader title="Time Slots" description="Define configured teaching periods." extraAction={<ImportExportActions kind="time-slots" canImport={canImport(role)} onComplete={refresh} />} />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Input className="max-w-sm" placeholder="Search time slots" value={search} onChange={(event) => setSearch(event.target.value)} />
        {canCreate(role) && <Button onClick={() => void openCreate()}><Plus className="mr-2 h-4 w-4" />Add Time Slot</Button>}
      </div>
      {error && <p className="mb-3 rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      <Card><CardContent className="p-0">{loading ? <p className="p-8 text-sm text-slate-500">Loading...</p> : <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead className="border-b bg-slate-50"><tr>{['Order', 'Label', 'Start', 'End', 'Break', 'Template'].map((heading) => <th key={heading} className="p-3">{heading}</th>)}</tr></thead><tbody>{items.map((slot) => <tr className="border-b" key={slot.id}><td className="p-3">{slot.order}</td><td className="p-3">{localizeTimes(slot.label)}</td><td className="p-3">{formatTime(slot.start_time)}</td><td className="p-3">{slot.end_time}</td><td className="p-3">{slot.is_break ? 'Yes' : 'No'}</td><td className="p-3">{slot.template_name || slot.template || '—'}</td></tr>)}</tbody></table></div>}<p className="border-t p-3 text-xs text-slate-500">{items.length} total records</p></CardContent></Card>
      {dialogOpen && <div className="fixed inset-0 z-20 flex items-center justify-center bg-black/30 p-4"><form onSubmit={save} className="w-full max-w-lg space-y-4 rounded-xl bg-white p-6"><h2 className="text-lg font-semibold">Add Time Slot</h2><label className="block text-sm">Label<Input required value={form.label} onChange={(event) => setForm({ ...form, label: event.target.value })} /></label><div className="grid grid-cols-2 gap-3"><label className="text-sm">Start Time<Input required type="time" value={form.start_time} onChange={(event) => setForm({ ...form, start_time: event.target.value })} /></label><label className="text-sm">End Time<Input required type="time" value={form.end_time} onChange={(event) => setForm({ ...form, end_time: event.target.value })} /></label></div><label className="block text-sm">Order<Input required min={1} type="number" value={form.order} onChange={(event) => setForm({ ...form, order: Number(event.target.value) })} /></label><label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.is_break} onChange={(event) => setForm({ ...form, is_break: event.target.checked })} />Break</label><label className="block text-sm">Template<select required className="mt-1 h-9 w-full rounded border px-2" value={form.template} onChange={(event) => setForm({ ...form, template: event.target.value })}><option value="">Select template</option>{templates.map((template) => <option key={template.id} value={template.id}>{template.name ?? template.id}</option>)}</select></label><div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={() => setDialogOpen(false)}>Cancel</Button><Button type="submit" disabled={saving}>{saving ? 'Saving...' : 'Save Time Slot'}</Button></div></form></div>}
    </main>
  </AdminLayout>;
}
