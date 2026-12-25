import { useLocalSearchParams, useRouter } from 'expo-router';
import { BellOff, ChevronRight } from 'lucide-react-native';
import { useEffect, useState } from 'react';
import { FlatList, Pressable, RefreshControl, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useMarkUpdateRead, useTimetableUpdates } from '@/api/hooks';
import { EmptyState, ErrorState, ListSkeleton } from '@/components/StateViews';
import { Card } from '@/components/ui/Card';
import { Text } from '@/components/ui/Text';
import { WhatChangedSheet } from '@/components/WhatChangedSheet';
import { updateSubtitle, type UpdateItem } from '@/lib/changes';
import { describeError } from '@/lib/client';
import { formatTime } from '@/lib/time';
import { MAX_CONTENT_WIDTH, touch } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const column = { width: '100%', maxWidth: MAX_CONTENT_WIDTH, alignSelf: 'center', paddingHorizontal: 20 } as const;

function when(iso: string) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return `${date.getDate()} ${MONTHS[date.getMonth()]}, ${formatTime(`${date.getHours()}:${String(date.getMinutes()).padStart(2, '0')}`)}`;
}

/** Past timetable changes for me, newest first. Kept on the server, so a missed push still shows here. */
export default function UpdatesScreen() {
  const { colors } = useTheme();
  const router = useRouter();
  const { id } = useLocalSearchParams<{ id?: string }>(); // a tapped push opens its change at once
  const updates = useTimetableUpdates();
  const markRead = useMarkUpdateRead();
  const [picked, setPicked] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const rows = updates.data?.results ?? [];
  const openId = picked ?? (id || null);
  const open = rows.find(row => row.id === openId) ?? null;
  const { mutate: markAsRead } = markRead;

  useEffect(() => { if (open && !open.is_read) markAsRead(open.id); }, [open, markAsRead]); // opening a change marks it read

  const show = (item: UpdateItem) => setPicked(item.id);
  const close = () => {
    setPicked(null);
    if (id) router.setParams({ id: undefined });
  };

  const refresh = async () => { setRefreshing(true); await updates.refetch(); setRefreshing(false); };

  return (
    <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: colors.background }}>
      <View style={[column, { paddingTop: 16, paddingBottom: 12, gap: 4 }]}>
        <Text variant="title" accessibilityRole="header">Updates</Text>
        <Text tone="muted">Changes to your timetable. Tap one to see what changed.</Text>
      </View>
      {updates.isLoading ? <View style={column}><ListSkeleton /></View>
        : updates.isError && !rows.length ? <View style={column}><ErrorState title="Could not load updates" message={describeError(updates.error)} onRetry={() => void updates.refetch()} /></View>
          : (
            <FlatList
              data={rows}
              keyExtractor={item => item.id}
              contentContainerStyle={[column, { gap: 10, paddingBottom: 24 }]}
              refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => void refresh()} colors={[colors.primary]} tintColor={colors.primary} />}
              ListEmptyComponent={<EmptyState icon={<BellOff size={28} color={colors.muted} />} title="No timetable changes yet" text="When a new timetable changes your classes, it shows here." />}
              renderItem={({ item }) => (
                <Pressable accessibilityRole="button" accessibilityHint="Shows what changed"
                  accessibilityLabel={`${item.is_read ? '' : 'New. '}${item.title}. ${updateSubtitle(item)}. ${when(item.created_at)}`}
                  onPress={() => show(item)}>
                  {({ pressed }) => (
                    <Card style={{ flexDirection: 'row', alignItems: 'center', gap: 12, padding: 14, minHeight: touch + 16, opacity: pressed ? 0.7 : 1 }}>
                      <View style={{ width: 10, height: 10, borderRadius: 5, backgroundColor: item.is_read ? 'transparent' : colors.primary }} />
                      <View style={{ flex: 1, gap: 2 }}>
                        <Text variant="bodyStrong" numberOfLines={1}>{item.title}</Text>
                        <Text variant="small" tone="muted" numberOfLines={1}>{updateSubtitle(item)}</Text>
                        <Text variant="caption" tone="muted">{when(item.created_at)}</Text>
                      </View>
                      <ChevronRight size={20} color={colors.muted} />
                    </Card>
                  )}
                </Pressable>
              )}
            />
          )}
      <WhatChangedSheet item={open} onClose={close} />
    </SafeAreaView>
  );
}
