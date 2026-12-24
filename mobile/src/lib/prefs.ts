import AsyncStorage from '@react-native-async-storage/async-storage';
import { useCallback, useEffect, useState } from 'react';

// Device settings only (nothing personal). Reminder delivery itself comes with the reminder milestone.
export type Prefs = { remindersEnabled: boolean; reminderMinutes: 5 | 10 | 15 | 30; biometricLock: boolean };
export const DEFAULT_PREFS: Prefs = { remindersEnabled: true, reminderMinutes: 10, biometricLock: false };
const KEY = 'device_prefs';

export async function readPrefs(): Promise<Prefs> {
  try { return { ...DEFAULT_PREFS, ...JSON.parse((await AsyncStorage.getItem(KEY)) ?? '{}') }; } catch { return DEFAULT_PREFS; }
}

export function usePrefs() {
  const [prefs, setPrefs] = useState<Prefs>(DEFAULT_PREFS);
  const [ready, setReady] = useState(false);
  useEffect(() => { readPrefs().then(value => { setPrefs(value); setReady(true); }); }, []);
  const update = useCallback((patch: Partial<Prefs>) => {
    setPrefs(current => { const next = { ...current, ...patch }; AsyncStorage.setItem(KEY, JSON.stringify(next)).catch(() => undefined); return next; });
  }, []);
  return { prefs, update, ready };
}

/** An "employee code" that is really a 10 digit mobile number is never shown. */
export const MOBILE_NUMBER = /^(\+?91)?[6-9]\d{9}$/;
export const safeEmployeeCode = (code?: string | null) => (!code || code === '-' || MOBILE_NUMBER.test(code.replace(/\s/g, '')) ? '-' : code);
