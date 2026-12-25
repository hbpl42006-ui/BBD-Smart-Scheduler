import { Inter_400Regular, Inter_500Medium, Inter_600SemiBold, Inter_700Bold, useFonts } from '@expo-google-fonts/inter';
import NetInfo from '@react-native-community/netinfo';
import { onlineManager, QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Stack, useRouter, useSegments } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState, View } from 'react-native';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { AuthProvider, useAuth } from '@/auth/AuthContext';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { LockScreen } from '@/components/LockScreen';
import { NotificationsBridge } from '@/hooks/useNotifications';
import { accessOf } from '@/lib/access';
import { readPrefs } from '@/lib/prefs';
import { isNetworkError } from '@/lib/client';
import { ThemeProvider, useTheme } from '@/theme/ThemeProvider';

void SplashScreen.preventAutoHideAsync();

// Queries pause while offline and refetch as soon as the phone is back online.
onlineManager.setEventListener(setOnline => NetInfo.addEventListener(state => setOnline(state.isConnected !== false)));

const RELOCK_AFTER_MS = 60_000;

function Gate() {
  const { status, user, signOut } = useAuth();
  const [locked, setLocked] = useState(false);
  const leftAt = useRef<number | null>(null);
  const unlock = useCallback(() => setLocked(false), []); // stable, so the lock screen asks only once
  const lockedSignOut = useCallback(() => { setLocked(false); void signOut(); }, [signOut]);

  // Optional app lock: on start, and when the app comes back after a minute in the background.
  useEffect(() => {
    if (status !== 'signedIn') return;
    readPrefs().then(prefs => setLocked(prefs.biometricLock));
    const sub = AppState.addEventListener('change', state => {
      if (state === 'background') leftAt.current = Date.now();
      if (state === 'active' && leftAt.current && Date.now() - leftAt.current > RELOCK_AFTER_MS) {
        readPrefs().then(prefs => setLocked(prefs.biometricLock));
      }
    });
    return () => sub.remove();
  }, [status]);
  const { colors, dark } = useTheme();
  const router = useRouter();
  const segments = useSegments();

  useEffect(() => {
    if (status === 'loading') return;
    const first = segments[0] as string | undefined;
    const target = status === 'signedOut' ? '/login' : user?.must_change_password ? '/change-password' : '/(tabs)';
    const here = first === 'login' ? '/login' : first === 'change-password' ? '/change-password' : '/(tabs)';
    if (here !== target) router.replace(target);
    void SplashScreen.hideAsync();
  }, [status, user, segments, router]);

  return (
    <>
      <StatusBar style={dark ? 'light' : 'dark'} />
      <Stack screenOptions={{ headerShown: false, animation: 'fade', contentStyle: { backgroundColor: colors.background } }} />
      {/* Reminders and push only for people with their own classes (linked to a Faculty record). */}
      {status === 'signedIn' && !user?.must_change_password && accessOf(user).has_own_timetable && <NotificationsBridge />}
      {locked && status === 'signedIn' && (
        <View style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 }}>
          <LockScreen onUnlock={unlock} onSignOut={lockedSignOut} />
        </View>
      )}
    </>
  );
}

export default function RootLayout() {
  const [fontsLoaded] = useFonts({ Inter_400Regular, Inter_500Medium, Inter_600SemiBold, Inter_700Bold });
  const [client] = useState(() => new QueryClient({
    defaultOptions: { queries: {
      staleTime: 60_000, gcTime: 24 * 60 * 60 * 1000, refetchOnReconnect: true,
      retry: (count, error) => count < 3 && (isNetworkError(error) || ((error as { response?: { status?: number } }).response?.status ?? 500) >= 500),
      retryDelay: attempt => Math.min(1000 * 2 ** attempt, 8000), // backoff 1s, 2s, 4s, 8s
    } },
  }));
  if (!fontsLoaded) return null;
  return (
    <GestureHandlerRootView style={{ flex: 1 }}>
      <SafeAreaProvider>
        <QueryClientProvider client={client}>
          <ThemeProvider>
            <ErrorBoundary>
              <AuthProvider><Gate /></AuthProvider>
            </ErrorBoundary>
          </ThemeProvider>
        </QueryClientProvider>
      </SafeAreaProvider>
    </GestureHandlerRootView>
  );
}
