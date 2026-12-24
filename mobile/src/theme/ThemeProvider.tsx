import AsyncStorage from '@react-native-async-storage/async-storage';
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { useColorScheme, useWindowDimensions } from 'react-native';
import { colorSchemes, TABLET_MIN_WIDTH, type Colors } from '.';

export type ThemeMode = 'system' | 'light' | 'dark';
const KEY = 'theme_mode';

type ThemeValue = { colors: Colors; dark: boolean; mode: ThemeMode; setMode: (mode: ThemeMode) => void; isTablet: boolean };
const ThemeContext = createContext<ThemeValue | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const system = useColorScheme();
  const { width } = useWindowDimensions();
  const [mode, setModeState] = useState<ThemeMode>('system');

  useEffect(() => { AsyncStorage.getItem(KEY).then(saved => { if (saved === 'light' || saved === 'dark' || saved === 'system') setModeState(saved); }).catch(() => undefined); }, []);
  const setMode = useCallback((next: ThemeMode) => { setModeState(next); AsyncStorage.setItem(KEY, next).catch(() => undefined); }, []);

  const dark = mode === 'dark' || (mode === 'system' && system === 'dark');
  const value = useMemo<ThemeValue>(() => ({
    colors: dark ? colorSchemes.dark : colorSchemes.light, dark, mode, setMode, isTablet: width >= TABLET_MIN_WIDTH,
  }), [dark, mode, setMode, width]);
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme() {
  const value = useContext(ThemeContext);
  if (!value) throw new Error('useTheme must be used inside ThemeProvider');
  return value;
}
