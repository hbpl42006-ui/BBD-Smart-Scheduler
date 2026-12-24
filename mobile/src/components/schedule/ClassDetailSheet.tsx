import { X } from 'lucide-react-native';
import { Modal, Pressable, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Text } from '@/components/ui/Text';
import { roomLabel, type ClassItem } from '@/lib/schedule';
import { formatRange } from '@/lib/time';
import { radius } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';
import { TypeChip } from './TypeChip';

function Line({ label, value }: { label: string; value: string }) {
  return (
    <View style={{ gap: 2 }}>
      <Text variant="caption" tone="muted">{label.toUpperCase()}</Text>
      <Text>{value}</Text>
    </View>
  );
}

/** The details of one class, used by the phone bottom sheet and the tablet side panel. */
export function ClassDetails({ item, initials }: { item: ClassItem; initials?: string }) {
  return (
    <View style={{ gap: 16 }}>
      <View style={{ gap: 4 }}>
        <Text variant="heading">{item.subject}</Text>
        <Text tone="muted">{item.code}</Text>
      </View>
      <TypeChip type={item.type} online={item.online} />
      <Line label="Time" value={`${formatRange(item.start, item.end)}${item.span > 1 ? ` (${item.span} periods)` : ''}`} />
      <Line label={item.sections.length > 1 ? 'Sections' : 'Section'} value={item.sections.join(', ')} />
      <Line label="Room" value={item.online ? 'Online class' : roomLabel(item)} />
      {!!initials && <Line label="Faculty" value={initials} />}
      {!!item.cancelledBy && <Line label="This date" value={`Replaced by ${item.cancelledBy}`} />}
      {!!item.temporary && <Line label="Plan" value={item.temporary} />}
    </View>
  );
}

/** Bottom sheet with the full details of one class (phone). */
export function ClassDetailSheet({ item, onClose, initials }: { item: ClassItem | null; onClose: () => void; initials?: string }) {
  const { colors, isTablet } = useTheme();
  const insets = useSafeAreaInsets();
  return (
    <Modal visible={!!item} transparent animationType="slide" onRequestClose={onClose} statusBarTranslucent>
      <Pressable accessibilityLabel="Close details" onPress={onClose} style={{ flex: 1, backgroundColor: colors.overlay }} />
      {item && (
        <View accessibilityViewIsModal style={{ backgroundColor: colors.card, borderTopLeftRadius: 24, borderTopRightRadius: 24, padding: 24, paddingBottom: 24 + insets.bottom, gap: 16,
          width: '100%', maxWidth: isTablet ? 560 : undefined, alignSelf: 'center' }}>
          <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
            <View style={{ width: 40, height: 4, borderRadius: 2, backgroundColor: colors.border, marginLeft: 'auto', marginRight: 'auto' }} />
          </View>
          <View style={{ flexDirection: 'row', gap: 12 }}>
            <View style={{ flex: 1 }}><ClassDetails item={item} initials={initials} /></View>
            <Pressable accessibilityRole="button" accessibilityLabel="Close" onPress={onClose} hitSlop={8}
              style={{ width: 44, height: 44, borderRadius: radius.button, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.background }}>
              <X size={20} color={colors.text} />
            </Pressable>
          </View>
        </View>
      )}
    </Modal>
  );
}
