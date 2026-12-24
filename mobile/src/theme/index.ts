import { Platform } from 'react-native';

export const palette = { navy: '#0B2A5B', crimson: '#D7263D' };

const light = {
  primary: palette.navy, onPrimary: '#FFFFFF', accent: palette.crimson,
  background: '#F7F8FB', card: '#FFFFFF', text: '#0F172A', muted: '#475569', border: '#E2E8F0',
  danger: '#B42318', dangerBg: '#FEF3F2', success: '#067647', successBg: '#ECFDF3',
  theory: '#1D4ED8', theoryBg: '#EAF1FF', practical: '#B45309', practicalBg: '#FFF4E0',
  free: '#EEF1F6', skeleton: '#E6E9F0', overlay: 'rgba(15,23,42,0.45)',
  soon: '#B45309', soonBg: '#FEF3C7', neutralChip: '#E8EDF6', neutralChipText: '#1E3A6E',
};
export type Colors = typeof light;
const dark: Colors = {
  primary: '#3B6FD8', onPrimary: '#FFFFFF', accent: '#FF6B7D',
  background: '#0B1220', card: '#111A2E', text: '#F1F5F9', muted: '#A8B3C7', border: '#22304A',
  danger: '#FDA29B', dangerBg: '#3A1614', success: '#6CE9A6', successBg: '#0F2A1D',
  theory: '#93B4FF', theoryBg: '#16243F', practical: '#FDBA74', practicalBg: '#33220D',
  free: '#17223A', skeleton: '#1B2740', overlay: 'rgba(0,0,0,0.6)',
  soon: '#FCD34D', soonBg: '#3A2A0A', neutralChip: '#22304A', neutralChipText: '#DCE6F7',
};
export const colorSchemes = { light, dark };

export const spacing = { xs: 4, sm: 8, md: 12, lg: 16, xl: 24, xxl: 32, xxxl: 48 } as const;
export const radius = { sm: 8, button: 12, card: 16, pill: 999 } as const;
export const touch = 48;

export const font = {
  regular: 'Inter_400Regular', medium: 'Inter_500Medium', semibold: 'Inter_600SemiBold', bold: 'Inter_700Bold',
} as const;
export const type = {
  title: { fontFamily: font.semibold, fontSize: 28, lineHeight: 34, letterSpacing: -0.4 },
  heading: { fontFamily: font.semibold, fontSize: 20, lineHeight: 26, letterSpacing: -0.2 },
  body: { fontFamily: font.regular, fontSize: 16, lineHeight: 24 },
  bodyStrong: { fontFamily: font.semibold, fontSize: 16, lineHeight: 24 },
  small: { fontFamily: font.regular, fontSize: 14, lineHeight: 20 },
  caption: { fontFamily: font.medium, fontSize: 12, lineHeight: 16, letterSpacing: 0.3 },
  number: { fontFamily: font.semibold, fontVariant: ['tabular-nums'] as ('tabular-nums')[] },
} as const;

export const shadow = (dark: boolean) => Platform.select({
  android: { elevation: dark ? 0 : 1 },
  default: { shadowColor: '#0B2A5B', shadowOpacity: dark ? 0 : 0.05, shadowRadius: 8, shadowOffset: { width: 0, height: 2 } },
})!;

/** Phone below 600 dp, tablet from 600 dp. */
export const TABLET_MIN_WIDTH = 600;
export const MAX_CONTENT_WIDTH = 720;
