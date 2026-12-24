import type { AxiosAdapter, InternalAxiosRequestConfig } from 'axios';
import { createClient } from '@/lib/client';
import type { TokenStore } from '@/lib/tokens';

function memoryTokens(access: string | null, refresh: string | null): TokenStore & { state: { access: string | null; refresh: string | null } } {
  const state = { access, refresh };
  return { state, getAccess: async () => state.access, getRefresh: async () => state.refresh,
    save: async (a, r) => { state.access = a; if (r) state.refresh = r; }, clear: async () => { state.access = null; state.refresh = null; } };
}
const reply = (config: InternalAxiosRequestConfig, status: number, data: unknown = {}) => {
  const response = { data, status, statusText: '', headers: {}, config };
  return status < 400 ? Promise.resolve(response) : Promise.reject(Object.assign(new Error(`HTTP ${status}`), { isAxiosError: true, config, response }));
};

test('a 401 refreshes the token once, retries the request and keeps the new rotated refresh token', async () => {
  const tokens = memoryTokens('old', 'r1');
  const seen: string[] = [];
  const adapter: AxiosAdapter = config => {
    seen.push(`${config.url}:${config.headers.Authorization ?? '-'}`);
    if (config.url?.endsWith('/auth/refresh/')) return reply(config, 200, { access: 'new', refresh: 'r2' });
    return config.headers.Authorization === 'Bearer new' ? reply(config, 200, { ok: true }) : reply(config, 401);
  };
  const client = createClient({ baseURL: 'http://x/api', tokens, adapter });
  const [a, b] = await Promise.all([client.get('/one/'), client.get('/two/')]);
  expect(a.data).toEqual({ ok: true }); expect(b.data).toEqual({ ok: true });
  expect(seen.filter(item => item.includes('/auth/refresh/'))).toHaveLength(1); // two requests, one refresh
  expect(tokens.state).toEqual({ access: 'new', refresh: 'r2' });
});

test('when the refresh token is rejected the session ends and tokens are cleared', async () => {
  const tokens = memoryTokens('old', 'dead');
  let expired = 0;
  const adapter: AxiosAdapter = config => reply(config, 401);
  const client = createClient({ baseURL: 'http://x/api', tokens, adapter, onSessionExpired: () => { expired += 1; } });
  await expect(client.get('/one/')).rejects.toBeTruthy();
  expect(expired).toBe(1);
  expect(tokens.state).toEqual({ access: null, refresh: null });
});

test('a failed login (401) is not retried and does not log anyone out', async () => {
  const tokens = memoryTokens(null, null);
  let calls = 0;
  const adapter: AxiosAdapter = config => { calls += 1; return reply(config, 401); };
  const client = createClient({ baseURL: 'http://x/api', tokens, adapter });
  await expect(client.post('/auth/login/', {})).rejects.toBeTruthy();
  expect(calls).toBe(1);
});

test('going offline during a refresh keeps the tokens', async () => {
  const tokens = memoryTokens('old', 'r1');
  const adapter: AxiosAdapter = config => config.url?.endsWith('/auth/refresh/')
    ? Promise.reject(Object.assign(new Error('Network Error'), { isAxiosError: true, config }))
    : reply(config, 401);
  const client = createClient({ baseURL: 'http://x/api', tokens, adapter });
  await expect(client.get('/one/')).rejects.toBeTruthy();
  expect(tokens.state).toEqual({ access: 'old', refresh: 'r1' });
});
