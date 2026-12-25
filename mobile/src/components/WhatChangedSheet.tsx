import { ArrowDown, X } from 'lucide-react-native';
import { Modal, Pressable, ScrollView, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Text } from '@/components/ui/Text';
import { changeAccessibilityLabel, changeLabel, changesOf, slotLine, updateSubtitle, type UpdateItem } from '@/lib/changes';
import { radius } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';

/** Bottom sheet: old and new for every change in one timetable update. */
export function WhatChangedSheet({ item, onClose }: { item: UpdateItem | null; onClose: () => void }) {
  const { colors, isTablet } = useTheme();
  const insets = useSafeAreaInsets();
  const changes = item ? changesOf(item) : [];
  return (
    <Modal visible={!!item} transparent animationType="slide" onRequestClose={onClose} statusBarTranslucent>
      <Pressable accessibilityLabel="Close what changed" onPress={onClose} style={{ flex: 1, backgroundColor: colors.overlay }} />
      {item && (
        <View accessibilityViewIsModal style={{ backgroundColor: colors.card, borderTopLeftRadius: 24, borderTopRightRadius: 24, padding: 24,
          paddingBottom: 24 + insets.bottom, gap: 16, maxHeight: '85%', width: '100%', maxWidth: isTablet ? 560 : undefined, alignSelf: 'center' }}>
          <View style={{ flexDirection: 'row', gap: 12, alignItems: 'flex-start' }}>
            <View style={{ flex: 1, gap: 2 }}>
              <Text variant="heading" accessibilityRole="header">What changed</Text>
              <Text tone="muted">{updateSubtitle(item)}</Text>
            </View>
            <Pressable accessibilityRole="button" accessibilityLabel="Close" onPress={onClose} hitSlop={8}
              style={{ width: 44, height: 44, borderRadius: radius.button, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.background }}>
              <X size={20} color={colors.text} />
            </Pressable>
          </View>
          <ScrollView contentContainerStyle={{ gap: 12 }}>
            {changes.length === 0 && <Text>{item.message}</Text>}
            {changes.map((change, index) => (
              <View key={index} accessible accessibilityLabel={changeAccessibilityLabel(change)}
                style={{ gap: 6, padding: 14, borderRadius: radius.card, backgroundColor: colors.background }}>
                <Text variant="bodyStrong">{changeLabel(change)}</Text>
                <View style={{ gap: 2 }}>
                  <Text variant="caption" tone="muted">WAS</Text>
                  <Text style={change.old ? undefined : { color: colors.muted }}>{slotLine(change.old)}</Text>
                </View>
                <ArrowDown size={16} color={colors.muted} />
                <View style={{ gap: 2 }}>
                  <Text variant="caption" tone="muted">NOW</Text>
                  <Text variant="bodyStrong" style={change.new ? undefined : { color: colors.muted }}>{slotLine(change.new)}</Text>
                </View>
              </View>
            ))}
          </ScrollView>
        </View>
      )}
    </Modal>
  );
}
