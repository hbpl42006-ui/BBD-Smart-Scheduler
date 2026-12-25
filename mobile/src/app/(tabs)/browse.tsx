import * as Haptics from 'expo-haptics';
import { ArrowLeft, ChevronRight, Lock, SearchX, Sun } from 'lucide-react-native';
import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { BackHandler, FlatList, Pressable, RefreshControl, ScrollView, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useBrowseOptions, useBrowseTimetable, useBrowseWorkload } from '@/api/hooks';
import type { BrowseClass, BrowseKind } from '@/api/types';
import { useAuth } from '@/auth/AuthContext';
import { ClassCard } from '@/components/schedule/ClassCard';
import { ClassDetailSheet } from '@/components/schedule/ClassDetailSheet';
import { EmptyState, ErrorState, ListSkeleton } from '@/components/StateViews';
import { Card } from '@/components/ui/Card';
import { Segments } from '@/components/ui/Segments';
import { Text } from '@/components/ui/Text';
import { TextField } from '@/components/ui/TextField';
import { accessOf } from '@/lib/access';
import { describeError } from '@/lib/client';
import { dayIndexOf, formatSection, type ClassItem } from '@/lib/schedule';
import { MAX_CONTENT_WIDTH, radius, touch } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';

type Mode = BrowseKind | 'workload';
type Target = { kind: BrowseKind; id: string };
type Row = { id: string; title: string; detail: string; hours?: { total: number; theory: number; practical: number } };

const MODES: { value: Mode; label: string }[] = [
  { value: 'faculty', label: 'Faculty' }, { value: 'section', label: 'Section' }, { value: 'room', label: 'Room' }, { value: 'workload', label: 'Workload' },
];
const column = { width: '100%', maxWidth: MAX_CONTENT_WIDTH, alignSelf: 'center', paddingHorizontal: 20 } as const;
const hours = (value: number) => `${Number.isInteger(value) ? value : value.toFixed(1)} h`;
const matches = (query: string, ...values: (string | number)[]) => {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const text = values.join(' ').toLowerCase();
  return words.every(word => text.includes(word));
};

/**
 * Read only Browse for HOD, Dean, Timetable Coordinator and Super Admin: the published timetable by faculty, section
 * and room, and the workload list. The server limits every list to the departments this person may see.
 */
export default function BrowseScreen() {
  const access = accessOf(useAuth().user);
  const [mode, setMode] = useState<Mode>('faculty');
  const [search, setSearch] = useState('');
  const [open, setOpen] = useState<Target | null>(null);
  if (open) return <TimetableView target={open} onBack={() => setOpen(null)} />;
  return <BrowseList access={access} mode={mode} setMode={setMode} search={search} setSearch={setSearch} onOpen={setOpen} />;
}

function BrowseList({ access, mode, setMode, search, setSearch, onOpen }: {
  access: ReturnType<typeof accessOf>; mode: Mode; setMode: (mode: Mode) => void;
  search: string; setSearch: (text: string) => void; onOpen: (target: Target) => void;
}) {
  const { colors } = useTheme();
  const ready = access.can_browse && access.browse_scope_ready;
  const options = useBrowseOptions(ready);
  const workload = useBrowseWorkload(ready && mode === 'workload');
  const [refreshing, setRefreshing] = useState(false);

  const rows: Row[] = useMemo(() => {
    const data = options.data;
    if (mode === 'workload') {
      return (workload.data?.faculty ?? []).filter(r => matches(search, r.name, r.employee_code, r.department)).map(r => ({
        id: r.id, title: r.name, detail: [r.employee_code, r.department].filter(Boolean).join(' | '),
        hours: { total: r.total_hours, theory: r.theory_hours, practical: r.practical_hours },
      }));
    }
    if (!data) return [];
    if (mode === 'faculty') return data.faculty.filter(f => matches(search, f.name, f.employee_code, f.department))
      .map(f => ({ id: f.id, title: f.name, detail: [f.employee_code, f.department].filter(Boolean).join(' | ') }));
    if (mode === 'section') return data.sections.filter(s => matches(search, s.name, formatSection(s.name), s.program, s.department))
      .map(s => ({ id: s.id, title: formatSection(s.name), detail: `${s.program} | Year ${s.year}` }));
    return data.rooms.filter(r => matches(search, r.name)).map(r => ({ id: r.id, title: r.name, detail: 'Room or lab' }));
  }, [mode, search, options.data, workload.data]);

  const active = mode === 'workload' ? workload : options;
  async function refresh() { setRefreshing(true); await Promise.all([options.refetch(), mode === 'workload' ? workload.refetch() : null]); setRefreshing(false); }
  const version = options.data?.version;

  const header = (
    <View style={{ gap: 14, paddingTop: 16, paddingBottom: 12 }}>
      <View style={{ gap: 4 }}>
        <Text variant="title">Browse</Text>
        <Text tone="muted">{access.browse_scope || 'Published timetable'}{version ? ` | ${version.label}` : ''}</Text>
      </View>
      {ready && (
        <>
          <Segments<Mode> label="Browse by" value={mode} options={MODES} onChange={next => { setMode(next); void Haptics.selectionAsync(); }} />
          <TextField label="Search" value={search} onChangeText={setSearch} placeholder={mode === 'section' ? 'Section or program' : mode === 'room' ? 'Room code' : 'Name, code or department'}
            autoCorrect={false} autoCapitalize="none" returnKeyType="search" clearButtonMode="while-editing" />
        </>
      )}
    </View>
  );

  let empty: ReactNode;
  if (!access.can_browse) empty = <EmptyState icon={<Lock size={36} color={colors.muted} />} title="Browse is not available" text="Browse is for HOD, Dean, Timetable Coordinator and Super Admin accounts." />;
  else if (!access.browse_scope_ready) empty = <EmptyState icon={<Lock size={36} color={colors.muted} />} title="Departments not set yet" text="Your HOD or Dean departments are not set yet. Ask the Super Admin to set them on the website." />;
  else if (active.isError) empty = <ErrorState title="Could not load Browse" message={describeError(active.error)} onRetry={() => active.refetch()} />;
  else if (active.isLoading) empty = <ListSkeleton rows={5} />;
  else if (!version && mode !== 'workload') empty = <EmptyState icon={<Sun size={36} color={colors.accent} />} title="No published timetable yet" text="Classes show here once the department publishes the timetable." />;
  else empty = <EmptyState icon={<SearchX size={36} color={colors.muted} />} title={search ? 'Nothing matches' : 'Nothing to show'} text={search ? 'Try a shorter name or another word.' : 'There is nothing in your departments for this list.'} />;

  return (
    <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: colors.background }}>
      <FlatList
        data={rows}
        keyExtractor={row => row.id}
        keyboardShouldPersistTaps="handled"
        ListHeaderComponent={header}
        ListEmptyComponent={<View>{empty}</View>}
        contentContainerStyle={[column, { paddingBottom: 24, gap: 10 }]}
        refreshControl={ready ? <RefreshControl refreshing={refreshing} onRefresh={refresh} colors={[colors.primary]} /> : undefined}
        renderItem={({ item }) => <ListRow row={item} onPress={() => onOpen({ kind: mode === 'workload' ? 'faculty' : mode, id: item.id })} />}
      />
    </SafeAreaView>
  );
}

function ListRow({ row, onPress }: { row: Row; onPress: () => void }) {
  const { colors } = useTheme();
  const label = `${row.title}, ${row.detail}${row.hours ? `, ${hours(row.hours.total)} a week` : ''}`;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={label} accessibilityHint="Opens the timetable" onPress={onPress}>
      {({ pressed }) => (
        <Card style={{ flexDirection: 'row', alignItems: 'center', gap: 12, padding: 14, minHeight: touch + 16, opacity: pressed ? 0.7 : 1 }}>
          <View style={{ flex: 1, gap: 2 }}>
            <Text variant="bodyStrong" numberOfLines={1}>{row.title}</Text>
            {!!row.detail && <Text variant="small" tone="muted" numberOfLines={1}>{row.detail}</Text>}
            {row.hours && <Text variant="caption" tone="muted">Theory {hours(row.hours.theory)} | Practical {hours(row.hours.practical)}</Text>}
          </View>
          {row.hours && <Text variant="heading" style={{ fontVariant: ['tabular-nums'] }}>{hours(row.hours.total)}</Text>}
          <ChevronRight size={20} color={colors.muted} />
        </Card>
      )}
    </Pressable>
  );
}

function toItem(entry: BrowseClass, dayIndex: number, index: number, showFaculty: boolean): ClassItem {
  return {
    key: `${dayIndex}-${index}-${entry.code}`, dayIndex, slotIndex: index, span: entry.periods,
    start: entry.start, end: entry.end, sections: entry.sections.map(formatSection), code: entry.code, subject: entry.subject, type: entry.type,
    rooms: entry.rooms, online: entry.rooms.length === 1 && entry.rooms[0] === 'ONLINE', labRoom: entry.rooms.some(room => /^lab/i.test(room)),
    periods: entry.periods, marker: '', faculty: showFaculty ? entry.faculty : undefined,
  };
}

function TimetableView({ target, onBack }: { target: Target; onBack: () => void }) {
  const { colors } = useTheme();
  const query = useBrowseTimetable(target.kind, target.id);
  const [day, setDay] = useState(() => dayIndexOf(new Date()) ?? 0);
  const [selected, setSelected] = useState<ClassItem | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => { // the phone's back button returns to the list
    const sub = BackHandler.addEventListener('hardwareBackPress', () => { onBack(); return true; });
    return () => sub.remove();
  }, [onBack]);

  const data = query.data;
  const days = data?.days ?? [];
  const classes = (days[day]?.classes ?? []).map((entry, index) => toItem(entry, day, index, target.kind !== 'faculty'));
  async function refresh() { setRefreshing(true); await query.refetch(); setRefreshing(false); }

  return (
    <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: colors.background }}>
      <ScrollView contentContainerStyle={[column, { paddingTop: 12, paddingBottom: 24, gap: 14 }]}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={refresh} colors={[colors.primary]} />}>
        <View style={{ flexDirection: 'row', alignItems: 'flex-start', gap: 8 }}>
          <Pressable accessibilityRole="button" accessibilityLabel="Back to the list" onPress={onBack} hitSlop={6}
            style={{ width: touch, height: touch, borderRadius: radius.button, alignItems: 'center', justifyContent: 'center', marginLeft: -12 }}>
            <ArrowLeft size={24} color={colors.text} />
          </Pressable>
          <View style={{ flex: 1, gap: 2, paddingTop: 4 }}>
            <Text variant="title" numberOfLines={2}>{data ? (target.kind === 'section' ? formatSection(data.title) : data.title) : ' '}</Text>
            {!!data && <Text tone="muted">{data.subtitle}</Text>}
            {!!data && <Text variant="caption" tone="muted">{data.version.label}, read only</Text>}
          </View>
        </View>

        {query.isError ? <ErrorState title="Could not load this timetable" message={describeError(query.error)} onRetry={() => query.refetch()} />
          : !data ? <ListSkeleton /> : (
            <>
              <View accessibilityRole="tablist" style={{ flexDirection: 'row', gap: 8 }}>
                {days.map((row, index) => {
                  const active = index === day;
                  return (
                    <Pressable key={row.day} accessibilityRole="tab" accessibilityState={{ selected: active }}
                      accessibilityLabel={`${row.day_full}, ${row.classes.length} ${row.classes.length === 1 ? 'class' : 'classes'}`}
                      onPress={() => { setDay(index); void Haptics.selectionAsync(); }}
                      style={{ flex: 1, minHeight: touch, borderRadius: radius.button, alignItems: 'center', justifyContent: 'center',
                        backgroundColor: active ? colors.primary : colors.card, borderWidth: 1, borderColor: active ? colors.primary : colors.border }}>
                      <Text variant="bodyStrong" tone={active ? 'onPrimary' : 'text'}>{row.day}</Text>
                      <Text variant="caption" tone={active ? 'onPrimary' : 'muted'}>{row.classes.length}</Text>
                    </Pressable>
                  );
                })}
              </View>
              <Text variant="heading">{days[day]?.day_full}</Text>
              {classes.length === 0
                ? <EmptyState icon={<Sun size={36} color={colors.accent} />} title="No classes" text="Nothing is scheduled on this day." />
                : classes.map(item => <ClassCard key={item.key} item={item} onPress={() => setSelected(item)} />)}
            </>
          )}
      </ScrollView>
      <ClassDetailSheet item={selected} onClose={() => setSelected(null)} initials={selected?.faculty?.join(', ')} />
    </SafeAreaView>
  );
}
