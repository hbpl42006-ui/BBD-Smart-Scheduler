import type { TokenStore } from './tokens';

// Web preview only (expo start --web, used for screenshots); the phone app uses tokens.ts and the Android Keystore.
// expo-secure-store has no web version, so tokens stay in memory and are gone when the page reloads. Never log them.
const memory = new Map<string, string>();

export const secureTokens: TokenStore = {
  getAccess: async () => memory.get('access_token') ?? null,
  getRefresh: async () => memory.get('refresh_token') ?? null,
  async save(access, refresh) {
    memory.set('access_token', access);
    if (refresh) memory.set('refresh_token', refresh);
  },
  async clear() { memory.clear(); },
};
