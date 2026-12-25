import { UserRound, Users } from 'lucide-react-native';
import { Pressable, View } from 'react-native';
import Animated, { useAnimatedStyle, useSharedValue, withTiming } from 'react-native-reanimated';
import { Text } from '@/components/ui/Text';
import { roomLabel, type ClassItem, type ClassStatus } from '@/lib/schedule';
import { formatRange, formatTime } from '@/lib/time';
import { radius, shadow } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';
import { RoomTag, TypeChip } from './TypeChip';

const AnimatedPressable = Animated.createAnimatedComponent(Pressable);

/** One class in a day list. Finished classes fade, the current one is outlined, cancelled ones are struck through. */
export function ClassCard({ item, status, onPress, showTimeColumn = true, tag }: { item: ClassItem; status?: ClassStatus; onPress?: () => void; showTimeColumn?: boolean; tag?: string }) {
  const { colors, dark } = useTheme();
  const scale = useSharedValue(1);
  const animated = useAnimatedStyle(() => ({ transform: [{ scale: scale.value }] }));
  const current = status === 'current' && !item.cancelledBy;
  const label = `${item.subject}, ${item.type}, ${formatRange(item.start, item.end)}, ${item.sections.join(' and ')}, ${roomLabel(item)}${item.faculty?.length ? `, ${item.faculty.join(' and ')}` : ''}${item.cancelledBy ? `, replaced by ${item.cancelledBy}` : ''}${current ? ', happening now' : tag ? `, ${tag}` : ''}`;
  return (
    <View style={{ flexDirection: 'row', gap: 12, opacity: status === 'done' || item.cancelledBy ? 0.55 : 1 }}>
      {showTimeColumn && (
        <View style={{ width: 72, paddingTop: 16 }}>
          <Text variant="small" style={{ fontVariant: ['tabular-nums'], fontFamily: 'Inter_600SemiBold' }}>{formatTime(item.start)}</Text>
          <Text variant="caption" tone="muted" style={{ fontVariant: ['tabular-nums'] }}>{formatTime(item.end)}</Text>
          {item.span > 1 && <Text variant="caption" tone="muted">{item.span} periods</Text>}
        </View>
      )}
      <AnimatedPressable accessibilityRole="button" accessibilityLabel={label} accessibilityHint="Opens the class details" onPress={onPress}
        onPressIn={() => scale.set(withTiming(0.98, { duration: 90 }))} onPressOut={() => scale.set(withTiming(1, { duration: 120 }))}
        style={[animated, { flex: 1, minHeight: 48, backgroundColor: colors.card, borderRadius: radius.card, padding: 16, gap: 8,
          borderWidth: current ? 2 : 1, borderColor: current ? colors.primary : colors.border }, shadow(dark)]}>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', gap: 8 }}>
          <Text variant="bodyStrong" style={{ flex: 1, textDecorationLine: item.cancelledBy ? 'line-through' : 'none' }} numberOfLines={2}>{item.subject}</Text>
          {current ? <View style={{ backgroundColor: colors.accent, borderRadius: 999, paddingHorizontal: 8, paddingVertical: 2, alignSelf: 'flex-start' }}><Text variant="caption" tone="onPrimary">Now</Text></View>
            : !!tag && <View style={{ backgroundColor: colors.theoryBg, borderRadius: 999, paddingHorizontal: 8, paddingVertical: 2, alignSelf: 'flex-start' }}><Text variant="caption" style={{ color: colors.theory }}>{tag}</Text></View>}
        </View>
        {!showTimeColumn && <Text variant="small" tone="muted" style={{ fontVariant: ['tabular-nums'] }}>{formatRange(item.start, item.end)}{item.span > 1 ? ` (${item.span} periods)` : ''}</Text>}
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 16, rowGap: 4 }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}><Users size={15} color={colors.muted} /><Text variant="small" tone="muted">{item.sections.join(', ')}</Text></View>
          {!item.online && <RoomTag rooms={item.rooms} labRoom={item.labRoom} practical={item.type === 'Practical'} color={colors.muted} />}
          {!!item.faculty?.length && <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}><UserRound size={15} color={colors.muted} /><Text variant="small" tone="muted">{item.faculty.join(', ')}</Text></View>}
        </View>
        <TypeChip type={item.type} online={item.online} />
        {!!item.cancelledBy && <Text variant="caption" tone="danger">Replaced by {item.cancelledBy}</Text>}
        {!!item.temporary && <Text variant="caption" tone="accent">Extra session: {item.temporary}</Text>}
      </AnimatedPressable>
    </View>
  );
}
