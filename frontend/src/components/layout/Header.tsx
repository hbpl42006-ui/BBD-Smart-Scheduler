'use client';
import React, { useEffect, useState } from 'react';
import { SidebarTrigger } from '@/components/ui/sidebar';
import { Bell, ChevronDown } from 'lucide-react';
import { me, logout } from '@/lib/api/auth';
import type { User } from '@/lib/api/types';
import Link from 'next/link';
import { NOTIFICATION_UNREAD_CHANGED, unreadNotificationCount } from '@/lib/api/notifications';

export function Header({ title }: { title: string }) {
  const [user, setUser] = useState<User | null>(null);
  const [unread, setUnread] = useState(0);
  useEffect(() => {
    me().then(setUser).catch(() => undefined);
    unreadNotificationCount().then(setUnread).catch(() => undefined);
    const onUnreadChanged = (event: Event) => {
      const count = (event as CustomEvent<{ count?: number }>).detail?.count;
      if (typeof count === 'number') setUnread(count);
    };
    window.addEventListener(NOTIFICATION_UNREAD_CHANGED, onUnreadChanged);
    return () => window.removeEventListener(NOTIFICATION_UNREAD_CHANGED, onUnreadChanged);
  }, []);
  const displayName = user?.faculty?.name || user?.display_name || [user?.first_name, user?.last_name].filter(Boolean).join(' ') || user?.email || 'User';
  const initials = user?.faculty?.initials || displayName.replace(/^(Dr\.|Mr\.|Ms\.|Mrs\.)\s*/i, '').trim().split(/\s+/).filter(Boolean).map((part) => part[0]).join('').slice(0, 2).toUpperCase() || '...';
  return (
    <header className="no-print sticky top-0 z-30 flex h-16 shrink-0 items-center gap-3 border-b border-slate-200/70 bg-white px-4 sm:gap-4 sm:px-8">
      <SidebarTrigger />
      <div className="flex-1"><p className="text-[11px] font-medium uppercase tracking-wider text-slate-400">BBD Smart Scheduler</p><h1 className="text-base font-semibold text-slate-900">{title}</h1></div>
      <Link href="/notifications" className="relative rounded-md p-2 text-slate-500 hover:bg-slate-100" aria-label="Notifications"><Bell className="h-5 w-5" />{unread>0&&<span className="absolute -right-1 -top-1 min-w-4 rounded-full bg-blue-600 px-1 text-center text-[10px] leading-4 text-white">{unread>99?'99+':unread}</span>}</Link>
      <button onClick={logout} title="Sign out" className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-blue-900 to-blue-600 text-xs font-semibold text-white shadow-sm sm:hidden">{initials}</button>
      <button onClick={logout} title="Sign out" className="hidden items-center gap-2 border-l pl-4 text-left sm:flex"><div className="flex h-8 w-8 items-center justify-center rounded-full bg-blue-100 text-xs font-semibold text-blue-700">{initials}</div><div><p className="text-sm font-medium">{user ? displayName : 'Loading...'}</p><p className="text-xs text-slate-400">{user?.role ?? user?.email ?? ''}</p></div><ChevronDown className="h-4 w-4 text-slate-400" /></button>
    </header>
  );
}
