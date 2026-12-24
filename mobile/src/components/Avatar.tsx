import { View } from 'react-native';
import { Text } from '@/components/ui/Text';
import { useTheme } from '@/theme/ThemeProvider';

const TITLES = /^(dr|mr|mrs|ms|miss|prof|er)\.?$/i;

/** "Mr. Satish Kumar Singh" -> "SS" (first and last name, titles skipped). */
export function initialsOf(name?: string | null) {
  const words = (name ?? '').replace(/[()]/g, ' ').split(/\s+/).filter(word => word && !TITLES.test(word));
  if (!words.length) return '?';
  return (words.length === 1 ? words[0].slice(0, 2) : `${words[0][0]}${words[words.length - 1][0]}`).toUpperCase();
}

export function Avatar({ name, size = 48 }: { name?: string | null; size?: number }) {
  const { colors } = useTheme();
  return (
    <View accessibilityElementsHidden importantForAccessibility="no-hide-descendants"
      style={{ width: size, height: size, borderRadius: size / 2, backgroundColor: colors.primary, alignItems: 'center', justifyContent: 'center' }}>
      <Text variant="bodyStrong" tone="onPrimary">{initialsOf(name)}</Text>
    </View>
  );
}
