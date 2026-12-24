import { CalendarCheck, Clock, MapPin, RefreshCw, Sun, Users, Wifi, X } from 'lucide-react-native';
import { useState } from 'react';
import { Pressable, RefreshControl, View } from 'react-native';
import Animated, { FadeInDown } from 'react-native-reanimated';
import { useMyPage, useMyTemporary } from '@/api/hooks';
import { ClassCard } from '@/components/schedule/ClassCard';
import { ClassDetailSheet } from '@/components/schedule/ClassDetailSheet';
import { Screen } from '@/components/Screen';
import { EmptyState, ErrorState, ListSkeleton } from '@/components/StateViews';
import { Skeleton } from '@/components/ui/Skeleton';
import { Text } from '@/components/ui/Text';
import { useNow } from '@/hooks/useNow';
import { useVersionBanner } from '@/hooks/useVersionBanner';
import { describeError } from '@/lib/client';
import {
  applyTemporary, classesForDay, classStatus, countdown, dayIndexOf, greeting, isoDate, minutesNow, nextClass, nextTeachingDay, roomLabel, type ClassItem,
} from '@/lib/schedule';
import { formatRange, formatTime } from '@/lib/time';
import { radius } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';

export default function HomeScreen() {
  const { colors } = useTheme();
  const now = useNow();
  const pageQuery = useMyPage();
  const tempQuery = useMyTemporary();
  const banner = useVersionBanner(pageQuery.data?.version);
  const [selected, setSelected] = useState<ClassItem | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const page = pageQuery.data?.page;
  const dayIndex = dayIndexOf(now);
  const today = isoDate(now);
  const minutes = minutesNow(now);
  const classes = page && dayIndex !== null ? applyTemporary(classesForDay(page, dayIndex), tempQuery.data?.plans, today, dayIndex) : [];
  const next = nextClass(classes, minutes);
  const free = page && dayIndex !== null ? page.rows[dayIndex]?.free : false;
  const upcoming = page && (dayIndex === null || free || !next) ? nextTeachingDay(page, now) : undefined;
  const activePlans = (tempQuery.data?.plans ?? []).filter(plan => plan.changes.length);

  async function refresh() {
    setRefreshing(true);
    await Promise.all([pageQuery.refetch(), tempQuery.refetch()]);
    setRefreshing(false);
  }

  return (
    <Screen edges={['top']} refreshControl={<RefreshControl refreshing={refreshing} onRefresh={refresh} tintColor={colors.primary} colors={[colors.primary]} />}>
      <View style={{ gap: 20, paddingBottom: 24 }}>
        <View style={{ gap: 2 }}>
          <Text tone="muted">{greeting(now)}</Text>
          {page ? <Text variant="title" numberOfLines={2}>{page.faculty.name}</Text> : <Skeleton width="70%" height={30} />}
          <Text tone="muted">{now.toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long' })}</Text>
        </View>

        {pageQuery.fromCache && pageQuery.savedAt && (
          <View style={{ alignSelf: 'flex-start', backgroundColor: colors.free, borderRadius: 999, paddingHorizontal: 12, paddingVertical: 4 }}>
            <Text variant="caption" tone="muted">Saved copy from {formatTime(new Date(pageQuery.savedAt).toTimeString().slice(0, 5))}</Text>
          </View>
        )}

        {banner.changed && pageQuery.data && (
          <View accessibilityRole="alert" style={{ flexDirection: 'row', alignItems: 'center', gap: 10, backgroundColor: colors.theoryBg, borderRadius: radius.card, padding: 14 }}>
            <RefreshCw size={18} color={colors.theory} />
            <Text variant="small" style={{ flex: 1, color: colors.theory }}>Timetable updated to {pageQuery.data.version.label}.</Text>
            <Pressable accessibilityRole="button" accessibilityLabel="Dismiss" onPress={banner.dismiss} hitSlop={10} style={{ width: 32, height: 32, alignItems: 'center', justifyContent: 'center' }}>
              <X size={18} color={colors.theory} />
            </Pressable>
          </View>
        )}

        {activePlans.map(plan => (
          <View key={plan.id} style={{ backgroundColor: colors.practicalBg, borderRadius: radius.card, padding: 14, gap: 4 }}>
            <Text variant="bodyStrong" style={{ color: colors.practical }}>{plan.title}</Text>
            <Text variant="small" style={{ color: colors.practical }}>
              {plan.start_date === plan.end_date ? plan.start_date : `${plan.start_date} to ${plan.end_date}`}: {plan.changes.filter(c => c.cancelled).length} of your classes replaced
              {plan.changes.some(c => !c.cancelled) ? `, ${plan.changes.filter(c => !c.cancelled).length} extra sessions` : ''}.
            </Text>
          </View>
        ))}

        {pageQuery.isError && !page ? (
          <ErrorState message={describeError(pageQuery.error)} onRetry={() => pageQuery.refetch()} />
        ) : !page ? (
          <><Skeleton height={170} radius={16} /><ListSkeleton rows={3} /></>
        ) : (
          <>
            {next ? (
              <Animated.View entering={FadeInDown.duration(400)}>
                <Pressable accessibilityRole="button" accessibilityLabel={`Next class ${next.subject}, ${formatRange(next.start, next.end)}, ${roomLabel(next)}, ${countdown(next, minutes)}`}
                  onPress={() => setSelected(next)} style={{ backgroundColor: colors.primary, borderRadius: 20, padding: 20, gap: 10 }}>
                  <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
                    <Text variant="caption" tone="onPrimary" style={{ opacity: 0.85 }}>{classStatus(next, minutes) === 'current' ? 'HAPPENING NOW' : 'NEXT CLASS'}</Text>
                    <View style={{ backgroundColor: colors.accent, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 4 }}>
                      <Text variant="caption" tone="onPrimary" style={{ fontVariant: ['tabular-nums'] }}>{countdown(next, minutes)}</Text>
                    </View>
                  </View>
                  <Text variant="title" tone="onPrimary" numberOfLines={2}>{next.subject}</Text>
                  <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 16 }}>
                    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}><Clock size={16} color={colors.onPrimary} /><Text tone="onPrimary" style={{ fontVariant: ['tabular-nums'] }}>{formatRange(next.start, next.end)}</Text></View>
                    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}><Users size={16} color={colors.onPrimary} /><Text tone="onPrimary">{next.sections.join(', ')}</Text></View>
                    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
                      {next.online ? <Wifi size={16} color={colors.onPrimary} /> : <MapPin size={16} color={colors.onPrimary} />}
                      <Text tone="onPrimary">{roomLabel(next)}</Text>
                    </View>
                  </View>
                </Pressable>
              </Animated.View>
            ) : dayIndex === null ? (
              <EmptyState icon={<Sun size={36} color={colors.accent} />} title="It's the weekend" text={upcoming ? `Next class: ${upcoming.date.toLocaleDateString('en-IN', { weekday: 'long' })} at ${formatTime(upcoming.first.start)}` : undefined} />
            ) : free ? (
              <EmptyState icon={<Sun size={36} color={colors.accent} />} title="Free day" text={`No classes today. Enjoy your day.${upcoming ? ` Next: ${upcoming.date.toLocaleDateString('en-IN', { weekday: 'long' })} at ${formatTime(upcoming.first.start)}.` : ''}`} />
            ) : (
              <EmptyState icon={<CalendarCheck size={36} color={colors.success} />} title="All done for today" text={upcoming ? `Next: ${upcoming.date.toLocaleDateString('en-IN', { weekday: 'long' })} at ${formatTime(upcoming.first.start)}` : undefined} />
            )}

            {classes.length > 0 && (
              <View style={{ gap: 12 }}>
                <Text variant="heading">Today</Text>
                {classes.map((item, index) => (
                  <Animated.View key={item.key} entering={FadeInDown.delay(60 * index).duration(350)}>
                    <ClassCard item={item} status={classStatus(item, minutes)} onPress={() => setSelected(item)} />
                  </Animated.View>
                ))}
              </View>
            )}
          </>
        )}
      </View>
      <ClassDetailSheet item={selected} onClose={() => setSelected(null)} />
    </Screen>
  );
}
