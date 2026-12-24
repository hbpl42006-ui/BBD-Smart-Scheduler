import AsyncStorage from '@react-native-async-storage/async-storage';
import { useCallback, useEffect, useState } from 'react';

import type { ReminderSound } from './reminderPlan';
import type { VoiceLanguage } from './voice';

// Device settings only (nothing personal). remindersEnabled and reminderMinutes mirror the server setting
// (/me/notification-settings/) so the phone's own backup reminders follow the same choice offline.
export type Prefs = {
  remindersEnabled: boolean; reminderMinutes: 5 | 10 | 15 | 30; quietDays: number[]; biometricLock: boolean;
  reminderSound: ReminderSound; speakAloud: boolean; voiceLanguage: VoiceLanguage;
  voiceCardDone: boolean;       // the "Phone bolkar class yaad dilaye?" card was answered
  notificationsAsked: boolean;  // the permission prompt was shown once after sign in
};
export const DEFAULT_PREFS: Prefs = {
  remindersEnabled: true, reminderMinutes: 10, quietDays: [5, 6], biometricLock: false,
  reminderSound: 'chime', speakAloud: true, voiceLanguage: 'hi', voiceCardDone: false, notificationsAsked: false,
};
export const PREFS_KEY = 'device_prefs';
const KEY = PREFS_KEY;
const listeners = new Set<(prefs: Prefs) => void>();

export async function readPrefs(): Promise<Prefs> {
  try { return { ...DEFAULT_PREFS, ...JSON.parse((await AsyncStorage.getItem(KEY)) ?? '{}') }; } catch { return DEFAULT_PREFS; }
}

/** Saves a change and tells every screen that uses usePrefs (and the reminder scheduler). */
export async function writePrefs(patch: Partial<Prefs>): Promise<Prefs> {
  const next = { ...(await readPrefs()), ...patch };
  await AsyncStorage.setItem(KEY, JSON.stringify(next)).catch(() => undefined);
  listeners.forEach(listener => listener(next));
  return next;
}

export function onPrefsChange(listener: (prefs: Prefs) => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function usePrefs() {
  const [prefs, setPrefs] = useState<Prefs>(DEFAULT_PREFS);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    readPrefs().then(value => { setPrefs(value); setReady(true); });
    return onPrefsChange(setPrefs);
  }, []);
  const update = useCallback((patch: Partial<Prefs>) => { void writePrefs(patch); }, []);
  return { prefs, update, ready };
}

/** An "employee code" that is really a 10 digit mobile number is never shown. */
export const MOBILE_NUMBER = /^(\+?91)?[6-9]\d{9}$/;
export const safeEmployeeCode = (code?: string | null) => (!code || code === '-' || MOBILE_NUMBER.test(code.replace(/\s/g, '')) ? '-' : code);
