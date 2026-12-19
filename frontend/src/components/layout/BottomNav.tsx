'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useState } from 'react';
import { BarChart3, CalendarDays, FileText, LayoutDashboard, Menu, Table, type LucideIcon } from 'lucide-react';
import { useSidebar } from '@/components/ui/sidebar';
import { me } from '@/lib/api/auth';
import type { Role } from '@/lib/permissions';

type Tab = [string, string, LucideIcon];
const home: Tab = ['Home', '/dashboard', LayoutDashboard];

function tabsFor(role?: Role): Tab[] {
  if (role === 'FACULTY') return [home, ['Timetable', '/my-timetable', CalendarDays], ['Workload', '/my-workload', BarChart3]];
  if (role === 'SUPER_ADMIN' || role === 'HOD_OR_DEAN_APPROVER') return [home, ['Sections', '/section-timetables', CalendarDays], ['Workload', '/faculty-workload', BarChart3], ['Timetables', '/timetables', Table]];
  return [home, ['Timetables', '/timetables', Table], ['Reports', '/reports', FileText]];
}

export function BottomNav() {
  const pathname = usePathname();
  const { setOpenMobile } = useSidebar();
  const [role, setRole] = useState<Role>();
  useEffect(() => { me().then(user => setRole(user.role as Role)).catch(() => setRole(undefined)); }, []);
  const item = 'flex min-h-14 flex-1 flex-col items-center justify-center gap-1 text-[11px] font-medium';

  return <nav aria-label="Primary" className="no-print fixed inset-x-0 bottom-0 z-30 flex border-t border-slate-200 bg-white px-1 pb-[env(safe-area-inset-bottom)] shadow-[0_-4px_20px_rgba(15,23,42,0.08)] md:hidden">
    {tabsFor(role).map(([label, href, Icon]) => {
      const active = pathname === href || pathname.startsWith(`${href}/`);
      return <Link key={href} href={href} aria-current={active ? 'page' : undefined} className={`${item} ${active ? 'text-blue-800' : 'text-slate-500'}`}><span className={`rounded-full px-4 py-1 ${active ? 'bg-blue-100' : ''}`}><Icon className="h-5 w-5" /></span>{label}</Link>;
    })}
    <button onClick={() => setOpenMobile(true)} className={`${item} text-slate-500`}><span className="px-4 py-1"><Menu className="h-5 w-5" /></span>More</button>
  </nav>;
}
