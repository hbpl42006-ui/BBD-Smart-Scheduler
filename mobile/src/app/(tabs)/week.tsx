import * as Haptics from 'expo-haptics';
import { Sun } from 'lucide-react-native';
import { useFocusEffect, useLocalSearchParams } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { FlatList, Pressable, RefreshControl, ScrollView, useWindowDimensions, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useMyPage } from '@/api/hooks';
import { PdfIconButton } from '@/components/PdfIconButton';
import { pdfFileName } from '@/lib/pdf';
import { ClassCard } from '@/components/schedule/ClassCard';
import { ClassDetails, ClassDetailSheet } from '@/components/schedule/ClassDetailSheet';
import { Card } from '@/components/ui/Card';
import { WeekGrid } from '@/components/schedule/WeekGrid';
import { EmptyState, ErrorState, ListSkeleton } from '@/components/StateViews';
import { Text } from '@/components/ui/Text';
import { describeError } from '@/lib/client';
import { classesForDay, dayIndexOf, weekLayout, type ClassItem } from '@/lib/schedule';
import { radius, touch } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';

export default function WeekScreen() {
  const { colors, isTablet } = useTheme();
  const { width } = useWindowDimensions();
  const query = useMyPage();
  const page = query.data?.page;
  const [day, setDay] = useState(() => dayIndexOf(new Date()) ?? 0);
  const [selected, setSelected] = useState<ClassItem | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const pager = useRef<FlatList<number>>(null);
  const userChose = useRef(false); // once the user picks a day, keep it while the app stays open
  const params = useLocalSearchParams<{ day?: string }>();


  // Coming back to the tab opens today again (Monday at the weekend), unless the user picked a day themselves.
  // Opened from Home's "This week" strip: that day wins (and counts as the user's choice).
  const handledParam = useRef<string | undefined>(undefined);
  useFocusEffect(useCallback(() => {
    const wanted = Number(params.day);
    const fromStrip = params.day !== undefined && params.day !== handledParam.current && wanted >= 0 && wanted <= 4;
    if (fromStrip) { handledParam.current = params.day; userChose.current = true; }
    if (!fromStrip && userChose.current) return;
    const target = fromStrip ? wanted : dayIndexOf(new Date()) ?? 0;
    setDay(target);
    requestAnimationFrame(() => pager.current?.scrollToIndex({ index: target, animated: false }));
  }, [params.day]));

  async function refresh() { setRefreshing(true); await query.refetch(); setRefreshing(false); }
  function choose(index: number) {
    if (index === day) return;
    userChose.current = true;
    setDay(index);
    void Haptics.selectionAsync();
    pager.current?.scrollToIndex({ index, animated: true });
  }

  const header = (
    <View style={{ paddingHorizontal: 20, paddingTop: 16, flexDirection: 'row', alignItems: 'flex-start', gap: 12 }}>
      <View style={{ flex: 1, gap: 4 }}>
        <Text variant="title">Week</Text>
        {page && <Text tone="muted">{page.totals.total} hours a week{page.totals.free_days.length ? `, free on ${page.totals.free_days.join(', ')}` : ''}</Text>}
      </View>
      {query.data && <PdfIconButton fileName={pdfFileName(query.data.page.faculty.name, query.data.version.label)} />}
    </View>
  );

  if (!page) {
    return (
      <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: colors.background }}>
        {header}
        <View style={{ padding: 20 }}>{query.isError ? <ErrorState message={describeError(query.error)} onRetry={() => query.refetch()} /> : <ListSkeleton />}</View>
      </SafeAreaView>
    );
  }

  if (isTablet) {
    const layout = weekLayout(width);
    const railWidth = 96; // navigation rail on the left
    const panelWidth = layout === 'side' ? 340 : 0;
    const gridWidth = width - railWidth - 48 - (panelWidth ? panelWidth + 16 : 0);
    const panel = (
      <Card style={{ width: layout === 'side' ? panelWidth : undefined, padding: 20, minHeight: 160 }}>
        {selected ? <ClassDetails item={selected} /> : <Text tone="muted">Tap a class in the grid to see its details here.</Text>}
      </Card>
    );
    return (
      <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: colors.background }}>
        <ScrollView contentContainerStyle={{ gap: 16, paddingBottom: 24 }} refreshControl={<RefreshControl refreshing={refreshing} onRefresh={refresh} colors={[colors.primary]} />}>
          {header}
          <View style={{ paddingHorizontal: 24, flexDirection: layout === 'side' ? 'row' : 'column', gap: 16, alignItems: 'flex-start' }}>
            <View style={{ width: layout === 'side' ? gridWidth : '100%' }}><WeekGrid page={page} width={layout === 'side' ? gridWidth : width - railWidth - 48} onSelect={setSelected} selectedKey={selected?.key} /></View>
            <View style={{ width: layout === 'side' ? panelWidth : '100%' }}>{panel}</View>
          </View>
        </ScrollView>
      </SafeAreaView>
    );
  }

  return (
    <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: colors.background }}>
      {header}
      <View accessibilityRole="tablist" style={{ flexDirection: 'row', gap: 8, paddingHorizontal: 20, paddingVertical: 14 }}>
        {page.rows.map((row, index) => {
          const active = index === day;
          return (
            <Pressable key={row.day} accessibilityRole="tab" accessibilityState={{ selected: active }} accessibilityLabel={`${row.day_full}${row.free ? ', free day' : ''}`}
              onPress={() => choose(index)}
              style={{ flex: 1, minHeight: touch, borderRadius: radius.button, alignItems: 'center', justifyContent: 'center',
                backgroundColor: active ? colors.primary : colors.card, borderWidth: 1, borderColor: active ? colors.primary : colors.border }}>
              <Text variant="bodyStrong" tone={active ? 'onPrimary' : 'text'}>{row.day}</Text>
              {row.free && <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: active ? colors.onPrimary : colors.accent, marginTop: 2 }} />}
            </Pressable>
          );
        })}
      </View>
      <FlatList
        ref={pager}
        data={page.rows.map((_, i) => i)}
        keyExtractor={index => String(index)}
        horizontal pagingEnabled showsHorizontalScrollIndicator={false}
        initialScrollIndex={day}
        onLayout={() => pager.current?.scrollToIndex({ index: day, animated: false })}
        getItemLayout={(_, index) => ({ length: width, offset: width * index, index })}
        onMomentumScrollEnd={event => {
          const index = Math.round(event.nativeEvent.contentOffset.x / width);
          if (index !== day) { userChose.current = true; setDay(index); void Haptics.selectionAsync(); }
        }}
        renderItem={({ item: index }) => {
          const classes = classesForDay(page, index);
          return (
            <ScrollView style={{ width }} contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 24, gap: 12 }}
              refreshControl={<RefreshControl refreshing={refreshing} onRefresh={refresh} colors={[colors.primary]} />}>
              <Text variant="heading">{page.rows[index].day_full}</Text>
              {classes.length === 0
                ? <EmptyState icon={<Sun size={36} color={colors.accent} />} title="Free day" text="No classes on this day." />
                : classes.map(item => <ClassCard key={item.key} item={item} onPress={() => setSelected(item)} />)}
            </ScrollView>
          );
        }}
      />
      <ClassDetailSheet item={selected} onClose={() => setSelected(null)} />
    </SafeAreaView>
  );
}
