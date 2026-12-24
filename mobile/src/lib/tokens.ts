import * as SecureStore from 'expo-secure-store';

// Tokens live only in the secure store (Android Keystore). Never log them.
export type TokenStore = {
  getAccess(): Promise<string | null>;
  getRefresh(): Promise<string | null>;
  save(access: string, refresh?: string): Promise<void>;
  clear(): Promise<void>;
};

export const secureTokens: TokenStore = {
  getAccess: () => SecureStore.getItemAsync('access_token'),
  getRefresh: () => SecureStore.getItemAsync('refresh_token'),
  async save(access, refresh) {
    await SecureStore.setItemAsync('access_token', access);
    if (refresh) await SecureStore.setItemAsync('refresh_token', refresh);
  },
  async clear() {
    await SecureStore.deleteItemAsync('access_token');
    await SecureStore.deleteItemAsync('refresh_token');
  },
};
