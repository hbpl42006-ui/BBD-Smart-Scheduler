import { Pressable, ScrollView, View } from 'react-native';
import type { Page } from '@/api/types';
import { Text } from '@/components/ui/Text';
import { classesForDay, roomLabel, type ClassItem } from '@/lib/schedule';
import { formatTime } from '@/lib/time';
import { useTheme } from '@/theme/ThemeProvider';

const DAY_W = 64, BREAK_W = 44, ROW_H = 92;

/** Width of each period column; the lunch column is narrow, like the PDF. */
export function columnWidths(page: Page, available: number) {
  const breaks = page.slots.filter(slot => slot.is_break).length;
  const periods = page.slots.length - breaks;
  const each = Math.max(112, Math.floor((available - DAY_W - breaks * BREAK_W) / Math.max(periods, 1)));
  return page.slots.map(slot => (slot.is_break ? BREAK_W : each));
}

/** Tablet week view: periods across, days down, a class spanning two periods drawn once. */
export function WeekGrid({ page, width, onSelect, selectedKey }: { page: Page; width: number; onSelect: (item: ClassItem) => void; selectedKey?: string }) {
  const { colors } = useTheme();
  const widths = columnWidths(page, width);
  const border = { borderColor: colors.border, borderRightWidth: 1, borderBottomWidth: 1 };
  return (
    <ScrollView horizontal showsHorizontalScrollIndicator={false}>
      <View style={{ borderTopWidth: 1, borderLeftWidth: 1, borderColor: colors.border, borderRadius: 12, overflow: 'hidden', backgroundColor: colors.card }}>
        <View style={{ flexDirection: 'row' }}>
          <View style={[{ width: DAY_W, height: 44, justifyContent: 'center', alignItems: 'center', backgroundColor: colors.primary }, border]}><Text variant="caption" tone="onPrimary">Day</Text></View>
          {page.slots.map((slot, i) => (
            <View key={slot.id} style={[{ width: widths[i], height: 44, justifyContent: 'center', alignItems: 'center', backgroundColor: colors.primary }, border]}>
              <Text variant="caption" tone="onPrimary" style={{ fontVariant: ['tabular-nums'] }}>{slot.is_break ? 'Lunch' : formatTime(slot.start)}</Text>
            </View>
          ))}
        </View>
        {page.rows.map((row, dayIndex) => {
          const classes = classesForDay(page, dayIndex);
          return (
            <View key={row.day} style={{ flexDirection: 'row', backgroundColor: row.free ? colors.free : colors.card }}>
              <View style={[{ width: DAY_W, height: ROW_H, justifyContent: 'center', alignItems: 'center' }, border]}>
                <Text variant="bodyStrong">{row.day}</Text>
                {row.free && <Text variant="caption" tone="muted">Free</Text>}
              </View>
              {row.cells.map(cell => {
                const w = widths.slice(cell.slot_index, cell.slot_index + cell.span).reduce((a, b) => a + b, 0);
                if (cell.kind === 'break') {
                  return <View key={cell.slot_index} style={[{ width: w, height: ROW_H, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.free }, border]}><Text variant="bodyStrong" tone="muted">{cell.letter}</Text></View>;
                }
                const here = classes.filter(item => item.slotIndex === cell.slot_index);
                return (
                  <View key={cell.slot_index} style={[{ width: w, height: ROW_H, padding: 4, gap: 4 }, border]}>
                    {here.map(item => {
                      const practical = item.type === 'Practical';
                      return (
                        <Pressable key={item.key} accessibilityRole="button" accessibilityLabel={`${row.day_full}, ${item.subject}, ${item.sections.join(' and ')}, ${roomLabel(item)}`}
                          onPress={() => onSelect(item)}
                          style={{ flex: 1, borderRadius: 8, padding: 6, justifyContent: 'center', backgroundColor: practical ? colors.practicalBg : colors.theoryBg,
                            borderWidth: selectedKey === item.key ? 2 : 0, borderColor: colors.primary }}>
                          <Text variant="caption" style={{ color: practical ? colors.practical : colors.theory }} numberOfLines={1}>{item.marker}</Text>
                          <Text variant="caption" numberOfLines={1}>{item.sections.join(', ')}</Text>
                          <Text variant="caption" tone="muted" numberOfLines={1}>{roomLabel(item)}</Text>
                        </Pressable>
                      );
                    })}
                  </View>
                );
              })}
            </View>
          );
        })}
      </View>
    </ScrollView>
  );
}
