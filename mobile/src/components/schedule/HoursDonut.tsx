import Svg, { Circle } from 'react-native-svg';
import { View } from 'react-native';
import { Text } from '@/components/ui/Text';
import { useTheme } from '@/theme/ThemeProvider';

/** Theory and practical share of the weekly hours, total in the middle. */
export function HoursDonut({ theory, practical, size = 148 }: { theory: number; practical: number; size?: number }) {
  const { colors } = useTheme();
  const stroke = 16, r = (size - stroke) / 2, c = 2 * Math.PI * r;
  const total = theory + practical;
  const theoryLength = total ? (theory / total) * c : 0;
  return (
    <View accessible accessibilityLabel={`${total} hours a week: ${theory} theory, ${practical} practical`} style={{ width: size, height: size, alignItems: 'center', justifyContent: 'center' }}>
      <Svg width={size} height={size} style={{ position: 'absolute', transform: [{ rotate: '-90deg' }] }}>
        <Circle cx={size / 2} cy={size / 2} r={r} stroke={total ? colors.practical : colors.free} strokeWidth={stroke} fill="none" />
        {total > 0 && <Circle cx={size / 2} cy={size / 2} r={r} stroke={colors.theory} strokeWidth={stroke} fill="none" strokeDasharray={`${theoryLength} ${c}`} strokeLinecap="butt" />}
      </Svg>
      <Text variant="title" style={{ fontVariant: ['tabular-nums'] }}>{total}</Text>
      <Text variant="caption" tone="muted">hours / week</Text>
    </View>
  );
}
