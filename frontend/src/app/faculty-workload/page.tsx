'use client';
import { useEffect, useState } from 'react';
import { AdminLayout } from '@/components/layout/AdminLayout';
import { Header } from '@/components/layout/Header';
import { Card, CardContent } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { FacultyTimetableView } from '@/components/FacultyTimetableView';
import { me } from '@/lib/api/auth';
import { schedulingApi } from '@/lib/api/scheduling';

type FacultyOption = { id: string; name: string; employee_code?: string | null; department: string };

export default function FacultyWorkloadPage() {
  const [options, setOptions] = useState<FacultyOption[]>([]);
  const [selected, setSelected] = useState('');
  const [query, setQuery] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    me().then(user => {
      if (!['SUPER_ADMIN', 'HOD_OR_DEAN_APPROVER'].includes(user.role)) { setError('You do not have permission to view Faculty workloads.'); setLoading(false); return; }
      schedulingApi.facultyWorkloadList().then(setOptions).catch(() => setError('Unable to load permitted Faculty.')).finally(() => setLoading(false));
    }).catch(() => { setError('Unable to load your account.'); setLoading(false); });
  }, []);

  const filtered = options.filter(item => `${item.name} ${item.employee_code ?? ''} ${item.department}`.toLowerCase().includes(query.toLowerCase()));
  return <AdminLayout><Header title="Faculty Workload" /><main className="p-3 sm:p-5 md:p-8">
    <div className="no-print mb-4"><h1 className="text-2xl font-semibold">Faculty Workload</h1><p className="text-sm text-slate-500">Weekly teaching load of each Faculty member, in the same format as the faculty timetable PDF. Shows the published timetable unless you choose the latest draft.</p></div>
    <Card className="no-print mb-5"><CardContent className="grid gap-3 p-4 md:grid-cols-[1fr_2fr]">
      <label className="text-sm font-medium">Search Faculty<Input value={query} onChange={event => setQuery(event.target.value)} placeholder="Name, employee code or department" className="mt-1" /></label>
      <label className="text-sm font-medium">Faculty
        <select className="mt-1 h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm" value={selected} onChange={event => setSelected(event.target.value)} disabled={loading}>
          <option value="">{loading ? 'Loading Faculty...' : 'Select Faculty'}</option>
          {filtered.map(item => <option key={item.id} value={item.id}>{item.name} ({item.employee_code || '-'}) · {item.department}</option>)}
        </select></label>
    </CardContent></Card>
    {error && <p role="alert" className="no-print mb-4 rounded-lg bg-red-50 p-3 text-sm text-red-800">{error}</p>}
    {selected ? <FacultyTimetableView facultyId={selected} allowDraft /> : !loading && !error && <p className="no-print text-sm text-slate-500">Select a Faculty member to see the timetable.</p>}
  </main></AdminLayout>;
}
