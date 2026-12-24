import axios, { AxiosError, create, isAxiosError, type AxiosInstance, type InternalAxiosRequestConfig } from 'axios';
import { API_URL } from './config';
import { secureTokens, type TokenStore } from './tokens';

type Retryable = InternalAxiosRequestConfig & { _retry?: boolean };
type Options = { baseURL: string; tokens: TokenStore; onSessionExpired?: () => void; adapter?: InternalAxiosRequestConfig['adapter'] };

export const isNetworkError = (error: unknown) => isAxiosError(error) && !error.response;

/**
 * Axios client that attaches the access token, and on a 401 refreshes it once (many requests share one refresh)
 * and repeats the request. If the refresh token is rejected the session ends (tokens cleared, handler called).
 */
export function createClient({ baseURL, tokens, onSessionExpired, adapter }: Options): AxiosInstance {
  const client = create({ baseURL, timeout: 20000, headers: { Accept: 'application/json' }, adapter });
  let refreshing: Promise<string | null> | null = null;

  async function refreshAccess(): Promise<string | null> {
    const refresh = await tokens.getRefresh();
    if (!refresh) return null;
    try {
      const { data } = await axios.post(`${baseURL}/auth/refresh/`, { refresh }, { timeout: 20000, adapter });
      await tokens.save(data.access, data.refresh); // refresh tokens rotate
      return data.access as string;
    } catch (error) {
      if (isNetworkError(error)) throw error; // offline is not a logout
      return null;
    }
  }

  client.interceptors.request.use(async config => {
    const access = await tokens.getAccess();
    if (access) config.headers.Authorization = `Bearer ${access}`;
    return config;
  });

  client.interceptors.response.use(undefined, async (error: AxiosError) => {
    const config = error.config as Retryable | undefined;
    const isAuthCall = /\/auth\/(login|refresh)\//.test(config?.url ?? '');
    if (error.response?.status === 401 && config && !config._retry && !isAuthCall) {
      config._retry = true;
      refreshing ??= refreshAccess().finally(() => { refreshing = null; });
      let access: string | null;
      try { access = await refreshing; } catch { throw error; }
      if (access) {
        config.headers.Authorization = `Bearer ${access}`;
        return client(config);
      }
      await tokens.clear();
      onSessionExpired?.();
    }
    throw error;
  });
  return client;
}

let expiredHandler: (() => void) | undefined;
export const setSessionExpiredHandler = (handler?: () => void) => { expiredHandler = handler; };
export const api = createClient({ baseURL: API_URL, tokens: secureTokens, onSessionExpired: () => expiredHandler?.() });

/** Message for a failed request, in plain words. */
export function describeError(error: unknown, fallback = 'Something went wrong. Please try again.') {
  if (isNetworkError(error)) return 'No internet connection. Check your network and try again.';
  if (isAxiosError(error)) {
    if (error.response?.status === 404 && error.response.data?.code === 'FACULTY_PROFILE_NOT_LINKED') {
      return 'Your account is not linked to a faculty record. Contact your department Timetable Coordinator.';
    }
    const detail = error.response?.data?.detail;
    if (typeof detail === 'string') return detail;
  }
  return fallback;
}
