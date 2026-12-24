import { Text as RNText, type TextProps } from 'react-native';
import { type } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';

type Variant = keyof typeof type;
type Props = TextProps & { variant?: Variant; tone?: 'text' | 'muted' | 'primary' | 'accent' | 'danger' | 'onPrimary' };

export function Text({ variant = 'body', tone = 'text', style, ...rest }: Props) {
  const { colors, isTablet } = useTheme();
  const base = type[variant];
  // Slightly larger on tablets; also scales with the phone's own font size setting.
  const sized = isTablet && 'fontSize' in base ? { fontSize: Math.round(base.fontSize * 1.08), lineHeight: 'lineHeight' in base ? Math.round(base.lineHeight * 1.08) : undefined } : null;
  return <RNText {...rest} style={[base, sized, { color: colors[tone] }, style]} />;
}
