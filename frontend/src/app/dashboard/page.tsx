'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { BookOpen, Building2, CalendarDays, CheckCircle2, Clock3, GraduationCap, Users } from 'lucide-react';
import { AdminLayout } from '@/components/layout/AdminLayout';
import { Header } from '@/components/layout/Header';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { getDashboardSummary, DashboardSummary } from '@/lib/api/dashboard';
import { me } from '@/lib/api/auth';
import { canCreate, canManageRooms, Role } from '@/lib/permissions';
import { ArrangementAttendanceSection } from '@/components/ArrangementAttendanceSection';
import { FacultyTimetableView } from '@/components/FacultyTimetableView';

const actions: [[string, string, typeof Users, string], [string, string, typeof BookOpen, string], [string, string, typeof Building2, string], [string, string, typeof GraduationCap, string], [string, string, typeof Clock3, string]] = [
  ['Add Faculty', '/faculty', Users, 'faculty'], ['Add Course', '/courses', BookOpen, 'academic'],
  ['Add Room', '/rooms-labs', Building2, 'room'], ['Add Section', '/academic-setup/sections', GraduationCap, 'academic'],
  ['Manage Time Slots', '/time-slots', Clock3, 'academic'],
];

export default function DashboardPage() {
  const [data, setData] = useState<DashboardSummary | null>(null);
  const [role, setRole] = useState<Role>();
  useEffect(() => {
    getDashboardSummary().then(setData);
    me().then(user => setRole(user.role as Role));
  }, []);
  const counts = data?.counts ?? {};
  const allowed = (kind: string) => kind === 'room' ? canManageRooms(role) : canCreate(role);
  const metrics: [[string, string | number, typeof CalendarDays], [string, string | number, typeof Clock3], [string, string | number, typeof BookOpen], [string, string | number, typeof CheckCircle2]] = [
    ['Active session', data?.active_session?.name ?? 'Not configured', CalendarDays],
    ['Active semester', data?.active_semester?.name ?? 'Not configured', Clock3],
    ['Programs', counts.programs ?? 0, BookOpen],
    ['Course offerings', counts.course_offerings ?? 0, CheckCircle2],
  ];

  if (role === 'FACULTY') return <AdminLayout><Header title="Dashboard" /><main className="space-y-6 p-3 sm:p-5 md:p-8">
    <div className="no-print"><h2 className="text-xl font-semibold">My Timetable</h2><p className="text-sm text-slate-500">Your own classes from the published timetable.</p></div>
    <FacultyTimetableView facultyId="me" />
    <div className="no-print"><ArrangementAttendanceSection /></div>
  </main></AdminLayout>;

  return <AdminLayout><Header title="Dashboard" /><main className="p-4 sm:p-5 md:p-8">
    <section className="rounded-3xl bg-gradient-to-br from-[#0b2559] via-[#143d8c] to-[#2563eb] p-5 text-white shadow-lg shadow-blue-900/20 sm:p-8">
      <h2 className="text-xl font-semibold tracking-tight sm:text-2xl md:text-3xl">Academic operations at a glance</h2>
      <p className="mt-1 text-sm text-blue-100">Live data from the scheduling service.</p>
      <div className="mt-5 grid grid-cols-2 gap-3 xl:grid-cols-4">{metrics.map(([label, value, Icon]) => <div key={label} className="rounded-2xl bg-white/10 p-3 ring-1 ring-white/15 sm:p-4"><Icon className="h-5 w-5 text-amber-300" /><p className="mt-3 text-lg font-semibold leading-tight">{value}</p><p className="mt-1 text-[11px] uppercase tracking-wide text-blue-100">{label}</p></div>)}</div>
    </section>
    <h3 className="mb-3 mt-6 text-sm font-semibold text-slate-900">Quick actions</h3>
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">{actions.filter(([, , , kind]) => allowed(kind)).map(([label, href, Icon]) => <Link href={href} key={label} className="flex items-center gap-3 rounded-2xl border border-slate-200/70 bg-white p-3 text-sm font-medium shadow-sm transition active:scale-[0.98] hover:shadow-md"><span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-blue-50 text-blue-700"><Icon className="h-5 w-5" /></span>{label}</Link>)}</div>
    <div className="mt-6 grid gap-4 xl:grid-cols-2">
      <Card className="rounded-2xl shadow-sm"><CardHeader><CardTitle>Current academic setup</CardTitle></CardHeader><CardContent className="grid grid-cols-2 gap-3">{[['sections', 'Sections'], ['faculty', 'Faculty'], ['rooms', 'Rooms'], ['courses', 'Courses']].map(([key, label]) => <div key={key} className="rounded-xl bg-slate-50 p-4"><p className="text-2xl font-semibold tabular-nums text-slate-900">{counts[key] ?? 0}</p><p className="mt-1 text-xs text-slate-500">{label}</p></div>)}</CardContent></Card>
      <Card className="rounded-2xl shadow-sm"><CardHeader><CardTitle>Timetable readiness</CardTitle></CardHeader><CardContent className="flex flex-wrap gap-2">{Object.entries(data?.readiness ?? {}).map(([key, ready]) => <span key={key} className={`inline-flex items-center gap-2 rounded-full px-3 py-1.5 text-xs font-medium capitalize ${ready ? 'bg-green-50 text-green-800' : 'bg-slate-100 text-slate-500'}`}><span className={`h-2 w-2 rounded-full ${ready ? 'bg-green-500' : 'bg-slate-400'}`} />{key.replaceAll('_', ' ')}</span>)}</CardContent></Card>
    </div>
  </main></AdminLayout>;
}
