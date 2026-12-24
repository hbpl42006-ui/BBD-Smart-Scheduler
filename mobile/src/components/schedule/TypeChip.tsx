import { BookOpen, FlaskConical, MapPin, Wifi } from 'lucide-react-native';
import { View } from 'react-native';
import { Text } from '@/components/ui/Text';
import { useTheme } from '@/theme/ThemeProvider';

/** The class type (Theory or Practical), from the class itself, never from the room. Online classes get a badge. */
export function TypeChip({ type, online, onDark = false }: { type: 'Theory' | 'Practical'; online?: boolean; onDark?: boolean }) {
  const { colors } = useTheme();
  const practical = type === 'Practical';
  const fg = onDark ? colors.onPrimary : practical ? colors.practical : colors.theory;
  const bg = onDark ? 'rgba(255,255,255,0.18)' : practical ? colors.practicalBg : colors.theoryBg;
  const Icon = practical ? FlaskConical : BookOpen;
  return (
    <View style={{ flexDirection: 'row', gap: 8, flexWrap: 'wrap' }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, backgroundColor: bg, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 4 }}>
        <Icon size={13} color={fg} />
        <Text variant="caption" style={{ color: fg }}>{type}</Text>
      </View>
      {online && (
        <View accessibilityLabel="Online class" style={{ flexDirection: 'row', alignItems: 'center', gap: 4, backgroundColor: onDark ? 'rgba(255,255,255,0.18)' : colors.successBg, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 4 }}>
          <Wifi size={13} color={onDark ? colors.onPrimary : colors.success} />
          <Text variant="caption" style={{ color: onDark ? colors.onPrimary : colors.success }}>Online</Text>
        </View>
      )}
    </View>
  );
}

/** Small room line: a flask only for a practical, otherwise a pin (a theory class in Lab515 keeps the pin). */
export function RoomTag({ rooms, practical, color, textTone = 'muted' }: { rooms: string[]; labRoom?: boolean; practical: boolean; color: string; textTone?: 'muted' | 'onPrimary' }) {
  const Icon = practical ? FlaskConical : MapPin;
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
      <Icon size={15} color={color} />
      <Text variant="small" tone={textTone}>{rooms.filter(Boolean).join(', ') || 'Room not set'}</Text>
    </View>
  );
}
