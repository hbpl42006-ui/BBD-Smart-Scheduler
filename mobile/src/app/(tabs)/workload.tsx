import { RefreshControl, View } from 'react-native';
import { useState } from 'react';
import { useMyPage } from '@/api/hooks';
import { PdfButton } from '@/components/PdfButton';
import { HoursDonut } from '@/components/schedule/HoursDonut';
import { TypeChip } from '@/components/schedule/TypeChip';
import { Screen } from '@/components/Screen';
import { ErrorState, ListSkeleton } from '@/components/StateViews';
import { Card } from '@/components/ui/Card';
import { Text } from '@/components/ui/Text';
import { describeError } from '@/lib/client';
import { pdfFileName } from '@/lib/pdf';
import { formatSection } from '@/lib/schedule';
import { radius } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';

const num = (value: string | number) => Number(String(value).replace(/[^\d.]/g, '')) || 0;

/** Same numbers as the web Faculty Workload report and the PDF: they come from the same page model. */
export default function WorkloadScreen() {
  const { colors, isTablet } = useTheme();
  const query = useMyPage();
  const [refreshing, setRefreshing] = useState(false);
  const data = query.data;
  const page = data?.page;
  async function refresh() { setRefreshing(true); await query.refetch(); setRefreshing(false); }

  return (
    <Screen edges={['top']} refreshControl={<RefreshControl refreshing={refreshing} onRefresh={refresh} colors={[colors.primary]} />}>
      <View style={{ gap: 24, paddingTop: 8, paddingBottom: 32 }}>
        <View style={{ gap: 4 }}>
          <Text variant="title">Workload</Text>
          {data && <Text tone="muted">Published timetable{data.version.published_at ? `, updated ${new Date(data.version.published_at).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })}` : ''}</Text>}
        </View>
        {query.isError && !page ? <ErrorState message={describeError(query.error)} onRetry={() => query.refetch()} /> : !page ? <ListSkeleton rows={3} /> : (
          <>
            <Card style={{ flexDirection: isTablet ? 'row' : 'column', alignItems: 'center', gap: 24, padding: 24 }}>
              <HoursDonut theory={num(page.totals.theory)} practical={num(page.totals.practical)} />
              <View style={{ flex: isTablet ? 1 : undefined, alignSelf: 'stretch', gap: 12 }}>
                {[['Theory', page.totals.theory, colors.theory], ['Practical', page.totals.practical, colors.practical]].map(([label, value, color]) => (
                  <View key={label} style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
                    <View style={{ width: 12, height: 12, borderRadius: 3, backgroundColor: color }} />
                    <Text style={{ flex: 1 }}>{label}</Text>
                    <Text variant="bodyStrong" style={{ fontVariant: ['tabular-nums'] }}>{value} h</Text>
                  </View>
                ))}
                <View style={{ height: 1, backgroundColor: colors.border }} />
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <Text style={{ flex: 1 }}>Free day</Text>
                  {page.totals.free_days.length ? page.totals.free_days.map(day => (
                    <View key={day} style={{ backgroundColor: colors.free, borderRadius: 999, paddingHorizontal: 12, paddingVertical: 4 }}><Text variant="caption">{day}</Text></View>
                  )) : <Text variant="bodyStrong">No free day this week</Text>}
                </View>
              </View>
            </Card>

            <View style={{ gap: 12 }}>
              <Text variant="heading">Courses</Text>
              {page.subjects.length === 0 && <Card><Text tone="muted">No classes allotted in the published timetable.</Text></Card>}
              {[...page.subjects].sort((a, b) => Number(a.kind === 'Practical') - Number(b.kind === 'Practical')).map(subject => ( // Theory first, then Practical
                <Card key={`${subject.code}-${subject.kind}`} style={{ gap: 8, padding: 16 }}>
                  <View style={{ flexDirection: 'row', gap: 12, alignItems: 'flex-start' }}>
                    <View style={{ flex: 1, gap: 2 }}>
                      <Text variant="bodyStrong">{subject.name}</Text>
                      <Text variant="small" tone="muted">{subject.code}</Text>
                    </View>
                    <View style={{ alignItems: 'flex-end', backgroundColor: colors.free, borderRadius: radius.sm, paddingHorizontal: 10, paddingVertical: 4 }}>
                      <Text variant="bodyStrong" style={{ fontVariant: ['tabular-nums'] }}>{subject.hours} h</Text>
                    </View>
                  </View>
                  <TypeChip type={subject.kind} />
                  <Text variant="small" tone="muted">{String(subject.sections).split(/\s*,\s*/).filter(Boolean).map(formatSection).join(', ')}</Text>
                </Card>
              ))}
            </View>
            <PdfButton fileName={pdfFileName(page.faculty.name, data!.version.label)} title="Download my timetable (PDF)" />
          </>
        )}
      </View>
    </Screen>
  );
}
