import { Text as RNText, type TextProps } from 'react-native';
import { type } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';

type Variant = keyof typeof type;
type Props = TextProps & { variant?: Variant; tone?: 'text' | 'muted' | 'primary' | 'accent' | 'danger' | 'onPrimary' };

export function Text({ variant = 'body', tone = 'text', style, ...rest }: Props) {
  const { colors } = useTheme();
  return <RNText {...rest} style={[type[variant], { color: colors[tone] }, style]} />; // scales with the phone's font size setting
}
