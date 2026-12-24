import { CalendarCheck, CalendarDays, Clock, Download, RefreshCw, Sun, Users, Wifi, WifiOff, X } from 'lucide-react-native';
import { useRouter } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, Pressable, RefreshControl, View } from 'react-native';
import Animated, { FadeInDown } from 'react-native-reanimated';
import { useMyPage, useMyTemporary } from '@/api/hooks';
import { ClassCard } from '@/components/schedule/ClassCard';
import { ClassDetailSheet } from '@/components/schedule/ClassDetailSheet';
import { Avatar } from '@/components/Avatar';
import { HeroBackground } from '@/components/schedule/HeroBackground';
import { RoomTag, TypeChip } from '@/components/schedule/TypeChip';
import { Screen } from '@/components/Screen';
import { EmptyState, ErrorState, ListSkeleton } from '@/components/StateViews';
import { Card } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { Text } from '@/components/ui/Text';
import { useNow } from '@/hooks/useNow';
import { useOnline } from '@/hooks/useOnline';
import { useVersionBanner } from '@/hooks/useVersionBanner';
import { describeError } from '@/lib/client';
import { downloadMyPdf, pdfFileName } from '@/lib/pdf';
import {
  applyTemporary, classesForDay, classStatus, dayIndexOf, dayStats, greeting, isoDate, minutesNow, nextChip, nextClass, nextWorkingDay, type ClassItem,
} from '@/lib/schedule';
import { formatRange, formatTime } from '@/lib/time';
import { radius, shadow } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';

const weekday = (date: Date) => date.toLocaleDateString('en-IN', { weekday: 'long' });

function Stat({ label, value }: { label: string; value: string }) {
  const { colors } = useTheme();
  return (
    <View accessible accessibilityLabel={`${label}: ${value}`} style={{ flex: 1, backgroundColor: colors.card, borderRadius: radius.card, borderWidth: 1, borderColor: colors.border, padding: 16, gap: 4 }}>
      <Text variant="caption" tone="muted">{label.toUpperCase()}</Text>
      <Text variant="heading" style={{ fontVariant: ['tabular-nums'] }} numberOfLines={1} adjustsFontSizeToFit>{value}</Text>
    </View>
  );
}

function Pill({ text }: { text: string }) {
  const { colors } = useTheme();
  return <View style={{ backgroundColor: colors.theoryBg, borderRadius: 999, paddingHorizontal: 12, paddingVertical: 4 }}><Text variant="caption" style={{ color: colors.theory }}>{text}</Text></View>;
}

export default function HomeScreen() {
  const { colors, dark } = useTheme();
  const router = useRouter();
  const now = useNow();
  const online = useOnline();
  const pageQuery = useMyPage();
  const tempQuery = useMyTemporary();
  const banner = useVersionBanner(pageQuery.data?.version);
  const [selected, setSelected] = useState<ClassItem | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [pdfBusy, setPdfBusy] = useState(false);
  const [pdfError, setPdfError] = useState('');

  const page = pageQuery.data?.page;
  const plans = tempQuery.data?.plans;
  const dayIndex = dayIndexOf(now);
  const minutes = minutesNow(now);
  const classes = page && dayIndex !== null ? applyTemporary(classesForDay(page, dayIndex), plans, isoDate(now), dayIndex) : [];
  const next = nextClass(classes, minutes);
  const free = page && dayIndex !== null ? page.rows[dayIndex]?.free : false;
  const stats = dayStats(classes);
  const tomorrow = nextWorkingDay(now);
  const tomorrowClasses = page ? applyTemporary(classesForDay(page, tomorrow.dayIndex), plans, isoDate(tomorrow.date), tomorrow.dayIndex) : [];
  const tomorrowStats = dayStats(tomorrowClasses);
  const isTomorrow = isoDate(tomorrow.date) === isoDate(new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1));
  const activePlans = (plans ?? []).filter(plan => plan.changes.length);
  const chip = next ? nextChip(next, minutes, formatTime) : undefined;
  const chipColors = chip?.tone === 'now' ? { bg: colors.accent, fg: colors.onPrimary }
    : chip?.tone === 'soon' ? { bg: colors.soonBg, fg: colors.soon } : { bg: 'rgba(255,255,255,0.16)', fg: colors.onPrimary };

  async function refresh() {
    setRefreshing(true);
    await Promise.all([pageQuery.refetch(), tempQuery.refetch()]);
    setRefreshing(false);
  }
  async function pdf() {
    if (!pageQuery.data) return;
    setPdfBusy(true); setPdfError('');
    try { await downloadMyPdf(pdfFileName(pageQuery.data.page.faculty.name, pageQuery.data.version.label)); }
    catch (e) { setPdfError(e instanceof Error ? e.message : 'Download failed.'); }
    finally { setPdfBusy(false); }
  }

  return (
    <Screen edges={['top']} refreshControl={<RefreshControl refreshing={refreshing} onRefresh={refresh} tintColor={colors.primary} colors={[colors.primary]} />}>
      <View style={{ gap: 24, paddingTop: 8, paddingBottom: 32 }}>
        <View style={{ flexDirection: 'row', alignItems: 'flex-end', gap: 16 }}>
          {page ? <Avatar name={page.faculty.name} /> : <Skeleton width={48} height={48} radius={24} />}
          <View style={{ flex: 1, gap: 4 }}>
            <Text tone="muted">{greeting(now)}</Text>
            {page ? <Text variant="title" numberOfLines={2}>{page.faculty.name}</Text> : <Skeleton width="70%" height={32} />}
            <Text tone="muted">{now.toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long' })}</Text>
          </View>
          {page && (
            <Pressable accessibilityRole="button" accessibilityLabel="Download my timetable PDF" onPress={pdf} disabled={pdfBusy} hitSlop={4}
              style={{ width: 44, height: 44, marginLeft: 8, borderRadius: radius.button, borderWidth: 1, borderColor: colors.border, backgroundColor: colors.card, alignItems: 'center', justifyContent: 'center' }}>
              {pdfBusy ? <ActivityIndicator color={colors.primary} /> : <Download size={20} color={colors.primary} />}
            </Pressable>
          )}
        </View>
        {!!pdfError && <Text variant="small" tone="danger" accessibilityRole="alert">{pdfError}</Text>}

        {(pageQuery.fromCache || !online) && pageQuery.savedAt && (
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, alignSelf: 'flex-start', backgroundColor: colors.free, borderRadius: 999, paddingHorizontal: 12, paddingVertical: 6 }}>
            <WifiOff size={14} color={colors.muted} />
            <Text variant="caption" tone="muted">Last updated {formatTime(new Date(pageQuery.savedAt).toTimeString().slice(0, 5))}{online ? '' : ', offline'}</Text>
          </View>
        )}

        {banner.changed && pageQuery.data && (
          <View accessibilityRole="alert" style={{ flexDirection: 'row', alignItems: 'center', gap: 12, backgroundColor: colors.theoryBg, borderRadius: radius.card, padding: 16 }}>
            <RefreshCw size={18} color={colors.theory} />
            <Text variant="small" style={{ flex: 1, color: colors.theory }}>Timetable updated to {pageQuery.data.version.label}.</Text>
            <Pressable accessibilityRole="button" accessibilityLabel="Dismiss" onPress={banner.dismiss} hitSlop={8} style={{ width: 40, height: 40, alignItems: 'center', justifyContent: 'center' }}>
              <X size={18} color={colors.theory} />
            </Pressable>
          </View>
        )}

        {activePlans.map(plan => {
          const replaced = plan.changes.filter(c => c.cancelled).length, extra = plan.changes.length - replaced;
          return (
            <View key={plan.id} style={{ backgroundColor: colors.practicalBg, borderRadius: radius.card, padding: 16, gap: 4 }}>
              <Text variant="bodyStrong" style={{ color: colors.practical }}>{plan.title}</Text>
              <Text variant="small" style={{ color: colors.practical }}>
                {plan.start_date === plan.end_date ? plan.start_date : `${plan.start_date} to ${plan.end_date}`}: {replaced} of your classes replaced{extra ? `, ${extra} extra sessions` : ''}.
              </Text>
            </View>
          );
        })}

        {pageQuery.isError && !page ? (
          <ErrorState message={describeError(pageQuery.error)} onRetry={() => pageQuery.refetch()} />
        ) : !page ? (
          <View style={{ gap: 16 }}><Skeleton height={176} radius={20} /><ListSkeleton rows={3} /></View>
        ) : (
          <>
            {next && chip ? (
              <Animated.View entering={FadeInDown.duration(400)}>
                <Pressable accessibilityRole="button" accessibilityLabel={`Next class ${next.subject}, ${formatRange(next.start, next.end)}, ${next.sections.join(' and ')}, ${next.online ? 'online' : next.rooms.join(', ')}, ${chip.text}`}
                  onPress={() => setSelected(next)} style={[{ backgroundColor: colors.primary, borderRadius: 20, padding: 24, gap: 12, overflow: 'hidden' }, shadow(dark)]}>
                  <HeroBackground />
                  <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                    <Text variant="caption" tone="onPrimary" style={{ opacity: 0.85 }}>{chip.tone === 'now' ? 'HAPPENING NOW' : 'NEXT CLASS'}</Text>
                    <View style={{ backgroundColor: chipColors.bg, borderRadius: 999, paddingHorizontal: 12, paddingVertical: 4 }}>
                      <Text variant="caption" style={{ color: chipColors.fg, fontVariant: ['tabular-nums'] }}>{chip.text}</Text>
                    </View>
                  </View>
                  <Text variant="title" tone="onPrimary" numberOfLines={2}>{next.subject}</Text>
                  <View style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 16, rowGap: 8 }}>
                    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}><Clock size={16} color={colors.onPrimary} /><Text tone="onPrimary" style={{ fontVariant: ['tabular-nums'] }}>{formatRange(next.start, next.end)}</Text></View>
                    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}><Users size={16} color={colors.onPrimary} /><Text tone="onPrimary">{next.sections.join(', ')}</Text></View>
                    {next.online
                      ? <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}><Wifi size={16} color={colors.onPrimary} /><Text tone="onPrimary">Online</Text></View>
                      : <RoomTag rooms={next.rooms} labRoom={next.labRoom} practical={next.type === 'Practical'} color={colors.onPrimary} textTone="onPrimary" />}
                  </View>
                  <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
                    <TypeChip type={next.type} online={next.online} onDark />
                    {next.span > 1 && <Text variant="caption" tone="onPrimary" style={{ opacity: 0.85 }}>{next.span} periods</Text>}
                  </View>
                </Pressable>
              </Animated.View>
            ) : dayIndex === null ? (
              <EmptyState icon={<Sun size={36} color={colors.accent} />} title="It's the weekend" text="No classes today." />
            ) : free ? (
              <EmptyState icon={<Sun size={36} color={colors.accent} />} title="Free day" text="No classes today. Enjoy your day." />
            ) : (
              <EmptyState icon={<CalendarCheck size={36} color={colors.success} />} title="All done for today" text="No more classes today." />
            )}

            <View style={{ gap: 8 }}>
              <Text variant="heading">Today at a glance</Text>
              <View style={{ flexDirection: 'row', gap: 8 }}>
                <Stat label="Classes" value={String(stats.count)} />
                <Stat label="Hours" value={stats.hours} />
                <Stat label={dayIndex === null ? 'Today' : free ? 'Today' : 'Next'} value={dayIndex === null ? 'Weekend' : free ? 'Free day' : next ? formatTime(next.start) : 'Done'} />
              </View>
            </View>

            {classes.length > 0 && (
              <View style={{ gap: 12 }}>
                <Text variant="heading">Today</Text>
                {classes.map((item, index) => (
                  <Animated.View key={item.key} entering={FadeInDown.delay(50 * index).duration(320)}>
                    <ClassCard item={item} status={classStatus(item, minutes)} onPress={() => setSelected(item)} />
                  </Animated.View>
                ))}
              </View>
            )}

            <Card style={{ gap: 12, padding: 16 }}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
                <CalendarDays size={18} color={colors.primary} />
                <Text variant="bodyStrong" style={{ flex: 1 }}>{isTomorrow ? `Tomorrow, ${weekday(tomorrow.date)}` : weekday(tomorrow.date)}</Text>
              </View>
              {tomorrowStats.count === 0 ? (
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
                  <Sun size={28} color={colors.accent} />
                  <View style={{ flex: 1 }}><Text variant="bodyStrong">Free day</Text><Text tone="muted">No classes. Enjoy the day.</Text></View>
                </View>
              ) : (
                <Pressable accessibilityRole="button" accessibilityLabel={`First class ${tomorrowStats.first?.subject} at ${formatTime(tomorrowStats.first?.start)}`}
                  onPress={() => tomorrowStats.first && setSelected(tomorrowStats.first)} style={{ gap: 8 }}>
                  <View style={{ flexDirection: 'row', gap: 8 }}>
                    <Pill text={`${tomorrowStats.count} ${tomorrowStats.count === 1 ? 'class' : 'classes'}`} />
                    <Pill text={tomorrowStats.hours} />
                  </View>
                  <Text variant="bodyStrong" style={{ fontVariant: ['tabular-nums'] }}>First class {formatTime(tomorrowStats.first?.start)}</Text>
                  <Text tone="muted">{tomorrowStats.first?.subject}</Text>
                  <Text variant="small" tone="muted">{tomorrowStats.first?.sections.join(', ')}, {tomorrowStats.first?.online ? 'Online' : tomorrowStats.first?.rooms.join(', ')}</Text>
                </Pressable>
              )}
            </Card>

            <View style={{ gap: 8 }}>
              <Text variant="heading">This week</Text>
              <View style={{ flexDirection: 'row', gap: 8 }}>
                {page.rows.map((row, index) => {
                  const count = classesForDay(page, index).length;
                  const isToday = index === dayIndex;
                  return (
                    <Pressable key={row.day} accessibilityRole="button" accessibilityLabel={`${row.day_full}: ${row.free ? 'free day' : `${count} classes`}. Opens the week.`}
                      onPress={() => router.navigate({ pathname: '/week', params: { day: String(index) } })}
                      style={{ flex: 1, minHeight: 64, borderRadius: radius.button, alignItems: 'center', justifyContent: 'center', gap: 2,
                        backgroundColor: isToday ? colors.primary : colors.card, borderWidth: 1, borderColor: isToday ? colors.primary : colors.border }}>
                      <Text variant="caption" tone={isToday ? 'onPrimary' : 'muted'}>{row.day}</Text>
                      <Text variant="heading" tone={isToday ? 'onPrimary' : 'text'} style={{ fontVariant: ['tabular-nums'] }}>{count}</Text>
                      {row.free && <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: isToday ? colors.onPrimary : colors.accent }} />}
                    </Pressable>
                  );
                })}
              </View>
            </View>
          </>
        )}
      </View>
      <ClassDetailSheet item={selected} onClose={() => setSelected(null)} />
    </Screen>
  );
}
