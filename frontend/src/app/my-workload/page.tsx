'use client';
import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { AdminLayout } from '@/components/layout/AdminLayout';
import { Header } from '@/components/layout/Header';
import { FacultyTimetableView } from '@/components/FacultyTimetableView';
import { me } from '@/lib/api/auth';

export default function MyWorkloadPage() {
  const router = useRouter();
  const [ok, setOk] = useState(false);
  useEffect(() => { me().then(user => { if (user.role !== 'FACULTY') router.replace('/dashboard'); else setOk(true); }).catch(() => router.replace('/login')); }, [router]);
  return <AdminLayout><Header title="My Workload" /><main className="p-3 sm:p-5 md:p-8">
    <div className="no-print mb-4"><h1 className="text-2xl font-semibold">My Workload</h1><p className="text-sm text-slate-500">Your weekly teaching load from the published timetable.</p></div>
    {ok && <FacultyTimetableView facultyId="me" />}
  </main></AdminLayout>;
}
