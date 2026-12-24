import { Inter_400Regular, Inter_500Medium, Inter_600SemiBold, Inter_700Bold, useFonts } from '@expo-google-fonts/inter';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Stack, useRouter, useSegments } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import { useEffect, useState } from 'react';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { AuthProvider, useAuth } from '@/auth/AuthContext';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { isNetworkError } from '@/lib/client';
import { ThemeProvider, useTheme } from '@/theme/ThemeProvider';

void SplashScreen.preventAutoHideAsync();

function Gate() {
  const { status, user } = useAuth();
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
