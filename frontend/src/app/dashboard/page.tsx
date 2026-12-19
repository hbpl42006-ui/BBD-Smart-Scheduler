'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { BookOpen, Building2, CalendarDays, CheckCircle2, Clock3, GraduationCap, Plus, Users } from 'lucide-react';
import { AdminLayout } from '@/components/layout/AdminLayout';
import { Header } from '@/components/layout/Header';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { getDashboardSummary, DashboardSummary } from '@/lib/api/dashboard';
import { me } from '@/lib/api/auth';
import { canCreate, canManageRooms, Role } from '@/lib/permissions';
import { ArrangementAttendanceSection } from '@/components/ArrangementAttendanceSection';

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

  return <AdminLayout><Header title="Dashboard" /><main className="p-3 sm:p-5 md:p-8">
    <h2 className="mb-2 text-xl sm:text-2xl md:text-3xl font-semibold">Academic operations at a glance</h2>
    <p className="mb-4 sm:mb-8 text-sm text-slate-500">Live data from the scheduling service.</p>
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{metrics.map(([label, value, Icon]) => <Card key={label}><CardContent className="p-5"><div className="flex items-center justify-between"><p className="text-xs uppercase text-slate-500">{label}</p><Icon className="h-5 w-5 text-blue-700" /></div><p className="mt-4 text-lg font-semibold">{value}</p></CardContent></Card>)}</div>
    <div className="mt-6 grid gap-6 xl:grid-cols-2">
      <Card><CardHeader><CardTitle>Current academic setup</CardTitle></CardHeader><CardContent className="grid grid-cols-2 gap-3">{[['sections', 'Sections'], ['faculty', 'Faculty'], ['rooms', 'Rooms'], ['courses', 'Courses']].map(([key, label]) => <div key={key} className="rounded border p-4"><p className="text-xs text-slate-500">{label}</p><p className="mt-2 font-medium">{counts[key] ?? 0}</p></div>)}</CardContent></Card>
      <Card><CardHeader><CardTitle>Timetable readiness</CardTitle></CardHeader><CardContent className="space-y-3">{Object.entries(data?.readiness ?? {}).map(([key, ready]) => <p key={key} className="text-sm"><span className={`mr-2 inline-block h-3 w-3 rounded-full ${ready ? 'bg-green-500' : 'bg-slate-300'}`} />{key.replaceAll('_', ' ')}</p>)}</CardContent></Card>
    </div>
    {role === 'FACULTY' && <div className="mt-6"><ArrangementAttendanceSection /></div>}
    <Card className="mt-6"><CardHeader><CardTitle>Quick actions</CardTitle></CardHeader><CardContent className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{actions.filter(([, , , kind]) => allowed(kind)).map(([label, href, Icon]) => <Link href={href} key={label} className="flex items-center gap-3 rounded border p-4 text-sm"><Icon className="h-4 w-4 text-blue-700" />{label}<Plus className="ml-auto h-4 w-4" /></Link>)}</CardContent></Card>
  </main></AdminLayout>;
}
