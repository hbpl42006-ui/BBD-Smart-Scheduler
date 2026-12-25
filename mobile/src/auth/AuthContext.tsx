import AsyncStorage from '@react-native-async-storage/async-storage';
import { useQueryClient } from '@tanstack/react-query';
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import axios from 'axios';
import { CACHE_KEYS } from '@/api/hooks';
import { accessOf, APP_REFUSED_MESSAGE, type AppAccess } from '@/lib/access';
import { api, describeError, isNetworkError, setSessionExpiredHandler } from '@/lib/client';
import { unregisterPushToken } from '@/lib/notifications';
import { secureTokens } from '@/lib/tokens';

export type User = {
  id: string; email: string; first_name: string; last_name: string; role: string; is_active: boolean;
  must_change_password?: boolean; faculty_id?: string | null; display_name?: string;
  faculty?: { id: string; name?: string; employee_code?: string | null; initials?: string } | null;
  app_access?: AppAccess;
};
type Status = 'loading' | 'signedOut' | 'signedIn';
type AuthValue = {
  status: Status; user: User | null;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  changePassword: (current: string, next: string) => Promise<void>;
};
const AuthContext = createContext<AuthValue | null>(null);
const USER_KEY = 'cached_user'; // name and ids only, no tokens

export { APP_REFUSED_MESSAGE };

export function loginErrorMessage(error: unknown) {
  if (isNetworkError(error)) return 'No internet connection. Check your network and try again.';
  if (axios.isAxiosError(error)) {
    const status = error.response?.status;
    if (status === 401) return 'Wrong email or password. Contact your Timetable Coordinator if this continues.';
    if (status === 403) return APP_REFUSED_MESSAGE; // the server refused this role or a switched off account
    if (status === 429) return 'Too many attempts. Please wait a minute and try again.';
    if (status && status >= 500) return 'The server has a problem right now. Please try again later.';
  }
  return 'Unable to sign in. Please try again.';
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>('loading');
  const [user, setUser] = useState<User | null>(null);
  const queryClient = useQueryClient();

  const finishSignOut = useCallback(async () => {
    await unregisterPushToken().catch(() => undefined); // this phone stops getting pushes and reminders for the account
    await secureTokens.clear();
    await AsyncStorage.multiRemove([USER_KEY, 'seen_version', ...CACHE_KEYS]).catch(() => undefined); // nothing of this faculty stays on the phone
    queryClient.clear();
    setUser(null);
    setStatus('signedOut');
  }, [queryClient]);

  useEffect(() => { setSessionExpiredHandler(() => { void finishSignOut(); }); return () => setSessionExpiredHandler(undefined); }, [finishSignOut]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      if (!(await secureTokens.getRefresh())) { if (!cancelled) setStatus('signedOut'); return; }
      try {
        const { data } = await api.get<User>('/auth/me/');
        if (cancelled) return;
        if (!accessOf(data).allowed) { await secureTokens.clear(); setStatus('signedOut'); return; } // role changed on the server
        await AsyncStorage.setItem(USER_KEY, JSON.stringify(data));
        setUser(data); setStatus('signedIn');
      } catch (error) {
        if (cancelled) return;
        if (isNetworkError(error)) { // offline start: open with the last known profile so cached timetables still show
          const cached = await AsyncStorage.getItem(USER_KEY);
          if (cached) { setUser(JSON.parse(cached)); setStatus('signedIn'); return; }
        }
        setStatus('signedOut');
      }
    })();
    return () => { cancelled = true; };
  }, []);

  const signIn = useCallback(async (email: string, password: string) => {
    let data: { access: string; refresh: string; user: User };
    // client: 'mobile' makes the server refuse roles that may not use the app, before any token is handed out.
    try { ({ data } = await api.post('/auth/login/', { email: email.trim(), password, client: 'mobile' })); } catch (error) { throw new Error(loginErrorMessage(error)); }
    if (!accessOf(data.user).allowed) throw new Error(APP_REFUSED_MESSAGE); // nothing was stored yet
    await secureTokens.save(data.access, data.refresh);
    await AsyncStorage.setItem(USER_KEY, JSON.stringify(data.user));
    setUser(data.user); setStatus('signedIn');
  }, []);

  const changePassword = useCallback(async (current: string, next: string) => {
    try { await api.post('/auth/change-password/', { current_password: current, new_password: next }); }
    catch (error) {
      if (axios.isAxiosError(error) && error.response?.status === 400) {
        const data = error.response.data as Record<string, unknown>;
        const first = Object.values(data).flat()[0];
        throw new Error(typeof first === 'string' ? first : 'The password was not accepted. Try a longer, harder one.');
      }
      throw new Error(describeError(error));
    }
    const { data } = await api.get<User>('/auth/me/');
    await AsyncStorage.setItem(USER_KEY, JSON.stringify(data));
    setUser(data);
  }, []);

  const value = useMemo(() => ({ status, user, signIn, signOut: finishSignOut, changePassword }), [status, user, signIn, finishSignOut, changePassword]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error('useAuth must be used inside AuthProvider');
  return value;
}
