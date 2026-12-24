import { BookOpen, FlaskConical, Wifi } from 'lucide-react-native';
import { View } from 'react-native';
import { Text } from '@/components/ui/Text';
import { useTheme } from '@/theme/ThemeProvider';

/** Theory and Practical in their own soft colours; labs get a flask, online classes an "Online" badge. */
export function TypeChip({ type, lab, online }: { type: 'Theory' | 'Practical'; lab?: boolean; online?: boolean }) {
  const { colors } = useTheme();
  const practical = type === 'Practical';
  const fg = practical ? colors.practical : colors.theory;
  const Icon = lab ? FlaskConical : BookOpen;
  return (
    <View style={{ flexDirection: 'row', gap: 6, flexWrap: 'wrap' }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, backgroundColor: practical ? colors.practicalBg : colors.theoryBg, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 3 }}>
        <Icon size={13} color={fg} />
        <Text variant="caption" style={{ color: fg }}>{lab ? 'Lab' : type}</Text>
      </View>
      {online && (
        <View accessibilityLabel="Online class" style={{ flexDirection: 'row', alignItems: 'center', gap: 4, backgroundColor: colors.successBg, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 3 }}>
          <Wifi size={13} color={colors.success} />
          <Text variant="caption" style={{ color: colors.success }}>Online</Text>
        </View>
      )}
    </View>
  );
}
