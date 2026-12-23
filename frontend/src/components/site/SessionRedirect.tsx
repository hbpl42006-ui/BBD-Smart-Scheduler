'use client';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';

function stillValid(token: string | null) {
  if (!token) return false;
  try {
    const payload = JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')));
    return typeof payload.exp === 'number' && payload.exp * 1000 > Date.now();
  } catch { return false; }
}

/** Signed in people who open "/" go to their dashboard. Search engines have no session, so they read the page. */
export function SessionRedirect() {
  const router = useRouter();
  useEffect(() => {
    if (stillValid(localStorage.getItem('access_token')) || stillValid(localStorage.getItem('refresh_token'))) router.replace('/dashboard');
  }, [router]);
  return null;
}
