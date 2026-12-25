'use client';

import * as React from 'react';
import Link from 'next/link';
import Image from 'next/image';
import { usePathname } from 'next/navigation';
import { me, logout } from '@/lib/api/auth';
import type { Role } from '@/lib/permissions';
import { canReviewTimetables } from '@/lib/permissions';
import {
  LogOut, KeyRound, BookOpen, Users, GraduationCap, DoorOpen, CalendarRange, Layers, Library, BarChart3, ListChecks,
  LayoutDashboard,
  Settings,
  Building,
  Clock,
  Table,
  Bell,
  FileText
  ,CalendarDays,ClipboardCheck
} from 'lucide-react';

import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from '@/components/ui/sidebar';

const navItems = [
  { title: 'Dashboard', url: '/dashboard', icon: LayoutDashboard, group: 'Workspace' },
  { title: 'My Timetable', url: '/my-timetable', icon: CalendarDays, group: 'Scheduling' },
  { title: 'My Workload', url: '/my-workload', icon: CalendarDays, group: 'Scheduling' },
  { title: 'Sessions', url: '/academic-setup/sessions', icon: CalendarRange, group: 'Academic Setup' },
  { title: 'Semesters', url: '/academic-setup/semesters', icon: Layers, group: 'Academic Setup' },
  { title: 'Programs', url: '/academic-setup/programs', icon: Library, group: 'Academic Setup' },
  { title: 'Courses', url: '/courses', icon: BookOpen, group: 'Academic Setup' },
  { title: 'Sections', url: '/academic-setup/sections', icon: GraduationCap, group: 'Academic Setup' },
  { title: 'Faculty', url: '/faculty', icon: Users, group: 'Academic Setup' },
  { title: 'Rooms & Labs', url: '/rooms-labs', icon: DoorOpen, group: 'Academic Setup' },
  { title: 'Time Slots', url: '/time-slots', icon: Clock, group: 'Academic Setup' },
  { title: 'Course Offerings', url: '/course-offerings', icon: ListChecks, group: 'Academic Setup' },
  { title: 'Faculty Workload', url: '/faculty-workload', icon: BarChart3, group: 'Scheduling' },
  { title: 'Faculty Availability', url: '/faculty-arrangements/availability', icon: Clock, group: 'Scheduling' },
  { title: 'Timetables', url: '/timetables', icon: Table, group: 'Scheduling' },
  { title: 'Temporary Schedules', url: '/temporary-schedules', icon: CalendarDays, group: 'Scheduling' },
  { title: 'Training Schedules', url: '/training-schedules', icon: CalendarDays, group: 'Scheduling' },
  { title: 'Section Timetables', url: '/section-timetables', icon: CalendarDays, group: 'Scheduling' },
  { title: 'Room Allocation', url: '/room-allocation', icon: Building, group: 'Scheduling' },
  { title: 'Faculty Arrangements', url: '/faculty-arrangements', icon: CalendarDays, group: 'Operations' },
  { title: 'Workload Policies', url: '/faculty-workload-policies', icon: Settings, group: 'Scheduling' },
  { title: 'Send Mail to Faculty', url: '/broadcasts', icon: Bell, group: 'Operations' },
  { title: 'Reports', url: '/reports', icon: FileText, group: 'Reporting' },
  { title: 'Notifications', url: '/notifications', icon: Bell, group: 'System' },
  { title: 'Data Reset', url: '/system/data-reset', icon: Settings, group: 'System' },
  { title: 'Approvals', url: '/approvals', icon: FileText, group: 'System' },
  { title: 'Academic Reconciliation', url: '/academic-reconciliation', icon: ClipboardCheck, group: 'Academic Setup' },
];

const GROUPS = ['Workspace', 'Scheduling', 'Operations', 'Academic Setup', 'Reporting', 'System'];

export function AppSidebar() {
  const pathname = usePathname();
  const { isMobile, setOpenMobile } = useSidebar();
  const closeMobile = () => { if (isMobile) setOpenMobile(false); };
  const [role, setRole] = React.useState<Role>();
  React.useEffect(() => { me().then(user => setRole(user.role as Role)).catch(() => setRole(undefined)); }, []);
  const visibleItems = navItems.filter(item => (item.url !== '/my-timetable' && item.url !== '/my-workload' || role === 'FACULTY') && (item.url !== '/faculty-workload' || ['SUPER_ADMIN', 'HOD_OR_DEAN_APPROVER'].includes(role ?? '')) && (item.url !== '/faculty-workload-policies' || ['SUPER_ADMIN','ACADEMIC_ADMIN','TIMETABLE_COORDINATOR'].includes(role ?? '')) && (item.url !== '/section-timetables' || ['SUPER_ADMIN', 'HOD_OR_DEAN_APPROVER'].includes(role ?? '')) && (item.url !== '/room-allocation' || role !== 'FACULTY') && (!['/temporary-schedules', '/training-schedules'].includes(item.url) || ['SUPER_ADMIN','ACADEMIC_ADMIN','TIMETABLE_COORDINATOR'].includes(role ?? '')) && (item.url !== '/approvals' || canReviewTimetables(role)) && (item.url !== '/academic-reconciliation' || ['SUPER_ADMIN','ACADEMIC_ADMIN'].includes(role ?? '')) && (item.url !== '/broadcasts' || ['SUPER_ADMIN','ACADEMIC_ADMIN'].includes(role ?? '')) && (item.url !== '/system/data-reset' || role === 'SUPER_ADMIN'));

  return (
    <Sidebar className="no-print">
      <SidebarHeader className="border-b border-slate-200">
        <div className="flex items-center gap-3 px-4 py-3 md:py-5">
          <Image src="/logo.png" alt="BBD Smart Scheduler" width={36} height={36} className="h-9 w-9 rounded-lg object-contain" priority />
          <div><div className="font-semibold tracking-tight">BBD Smart Scheduler</div><div className="text-[10px] uppercase tracking-wider text-slate-500">Academic management</div></div>
        </div>
      </SidebarHeader>
      <SidebarContent className="overscroll-contain pb-4">
        {GROUPS.map(group => {
          const items = visibleItems.filter(item => item.group === group);
          if (!items.length) return null;
          return <SidebarGroup key={group} className="py-1 md:py-2">
            <SidebarGroupLabel className="px-3 text-[10px] font-semibold uppercase tracking-widest text-slate-400">{group}</SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu className="gap-0.5 md:gap-1">
                {items.map(item => (
                  <SidebarMenuItem key={item.url}>
                    <SidebarMenuButton isActive={pathname === item.url} className="h-10 rounded-xl data-[active]:bg-blue-50 data-[active]:text-blue-800 md:h-9" render={<Link href={item.url} onClick={closeMobile} />}>
                      <item.icon className="h-4 w-4" />
                      <span>{item.title}</span>
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                ))}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>;
        })}
      </SidebarContent>
      <SidebarFooter className="border-t border-slate-200 p-2 pb-[calc(0.5rem+env(safe-area-inset-bottom))] md:p-3">
        <Link href="/change-password" className="flex h-11 items-center gap-3 rounded-xl px-3 text-sm font-medium text-slate-600 hover:bg-slate-100"><KeyRound className="h-4 w-4" />Change password</Link>
        <button onClick={logout} className="flex h-11 items-center gap-3 rounded-xl px-3 text-sm font-medium text-red-600 hover:bg-red-50"><LogOut className="h-4 w-4" />Sign out</button>
      </SidebarFooter>
    </Sidebar>
  );
}
