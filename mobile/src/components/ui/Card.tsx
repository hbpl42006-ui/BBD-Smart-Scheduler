import { View, type ViewProps } from 'react-native';
import { radius, shadow } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';

export function Card({ style, ...rest }: ViewProps) {
  const { colors, dark } = useTheme();
  return <View {...rest} style={[{ backgroundColor: colors.card, borderRadius: radius.card, borderWidth: 1, borderColor: colors.border, padding: 16 }, shadow(dark), style]} />;
}
