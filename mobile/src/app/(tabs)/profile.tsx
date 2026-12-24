import Constants from 'expo-constants';
import * as LocalAuthentication from 'expo-local-authentication';
import { BellRing, Fingerprint, Info, LogOut, Palette } from 'lucide-react-native';
import { useEffect, useState, type ReactNode } from 'react';
import { Alert, Pressable, Switch, View } from 'react-native';
import { useMyPage } from '@/api/hooks';
import { useAuth } from '@/auth/AuthContext';
import { Screen } from '@/components/Screen';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { Text } from '@/components/ui/Text';
import { safeEmployeeCode, usePrefs, type Prefs } from '@/lib/prefs';
import { radius, touch } from '@/theme';
import { useTheme, type ThemeMode } from '@/theme/ThemeProvider';

function Row({ label, value }: { label: string; value?: string }) {
  return (
    <View style={{ gap: 2 }}>
      <Text variant="caption" tone="muted">{label.toUpperCase()}</Text>
      {value === undefined ? <Skeleton width="60%" height={18} /> : <Text selectable>{value}</Text>}
    </View>
  );
}

function Section({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <Card style={{ gap: 16, padding: 16 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>{icon}<Text variant="bodyStrong">{title}</Text></View>
      {children}
    </Card>
  );
}

function Segments<T extends string | number>({ value, options, onChange, label }: { value: T; options: { value: T; label: string }[]; onChange: (v: T) => void; label: string }) {
  const { colors } = useTheme();
  return (
    <View accessibilityRole="radiogroup" accessibilityLabel={label} style={{ flexDirection: 'row', gap: 8 }}>
      {options.map(option => {
        const active = option.value === value;
        return (
          <Pressable key={String(option.value)} accessibilityRole="radio" accessibilityState={{ checked: active }} onPress={() => onChange(option.value)}
            style={{ flex: 1, minHeight: touch, borderRadius: radius.button, alignItems: 'center', justifyContent: 'center',
              backgroundColor: active ? colors.primary : colors.background, borderWidth: 1, borderColor: active ? colors.primary : colors.border }}>
            <Text variant="bodyStrong" tone={active ? 'onPrimary' : 'text'}>{option.label}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

export default function ProfileScreen() {
  const { user, signOut } = useAuth();
  const { colors, mode, setMode } = useTheme();
  const page = useMyPage().data?.page;
  const { prefs, update } = usePrefs();
  const [biometricAvailable, setBiometricAvailable] = useState(false);

  useEffect(() => {
    (async () => setBiometricAvailable((await LocalAuthentication.hasHardwareAsync()) && (await LocalAuthentication.isEnrolledAsync())))().catch(() => setBiometricAvailable(false));
  }, []);

  async function toggleBiometric(next: boolean) {
    if (next) {
      const result = await LocalAuthentication.authenticateAsync({ promptMessage: 'Confirm to turn on the app lock' });
      if (!result.success) return;
    }
    update({ biometricLock: next });
  }
  function confirmSignOut() {
    Alert.alert('Sign out?', 'Your saved timetable on this phone will be removed.', [
      { text: 'Cancel', style: 'cancel' },
      { text: 'Sign out', style: 'destructive', onPress: () => { void signOut(); } },
    ]);
  }

  return (
    <Screen edges={['top']}>
      <View style={{ gap: 16, paddingTop: 8, paddingBottom: 32 }}>
        <Text variant="title" style={{ marginBottom: 8 }}>Profile</Text>

        <Card style={{ gap: 16, padding: 16 }}>
          <Row label="Name" value={page?.faculty.name ?? user?.faculty?.name ?? user?.display_name} />
          <Row label="Employee code" value={page ? safeEmployeeCode(page.faculty.employee_code) : undefined} />
          <Row label="Department" value={page?.faculty.department} />
          <Row label="Email" value={user?.email ?? ''} />
          <Text variant="caption" tone="muted">These details come from the university records. Contact your Timetable Coordinator to correct them.</Text>
        </Card>

        <Section icon={<Palette size={18} color={colors.primary} />} title="Appearance">
          <Segments<ThemeMode> label="Theme" value={mode} onChange={setMode}
            options={[{ value: 'system', label: 'System' }, { value: 'light', label: 'Light' }, { value: 'dark', label: 'Dark' }]} />
        </Section>

        <Section icon={<BellRing size={18} color={colors.primary} />} title="Class reminders">
          {/* Not active yet: real reminders arrive with the reminder milestone, so the controls are shown but disabled. */}
          <View style={{ position: 'absolute', top: 16, right: 16, backgroundColor: colors.soonBg, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 3 }}>
            <Text variant="caption" style={{ color: colors.soon }}>Coming soon</Text>
          </View>
          <View style={{ opacity: 0.45, gap: 16 }} pointerEvents="none" accessibilityState={{ disabled: true }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
              <Text style={{ flex: 1 }}>Remind me before each class</Text>
              <Switch accessibilityLabel="Class reminders, coming soon" disabled value={prefs.remindersEnabled}
                trackColor={{ true: colors.primary, false: colors.border }} thumbColor={colors.card} />
            </View>
            <Segments<Prefs['reminderMinutes']> label="Minutes before the class" value={prefs.reminderMinutes} onChange={() => undefined}
              options={[5, 10, 15, 30].map(m => ({ value: m as Prefs['reminderMinutes'], label: `${m} min` }))} />
          </View>
          <Text variant="caption" tone="muted">Class reminder alerts are coming in a later update.</Text>
        </Section>

        {biometricAvailable && (
          <Section icon={<Fingerprint size={18} color={colors.primary} />} title="App lock">
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
              <Text style={{ flex: 1 }}>Unlock with fingerprint or face</Text>
              <Switch accessibilityLabel="App lock" value={prefs.biometricLock} onValueChange={toggleBiometric}
                trackColor={{ true: colors.primary, false: colors.border }} thumbColor={colors.card} />
            </View>
          </Section>
        )}

        <Section icon={<Info size={18} color={colors.primary} />} title="About">
          <Text tone="muted">BBD Smart Scheduler for faculty, BBD University, School of Engineering.</Text>
          <Text tone="muted">Version {Constants.expoConfig?.version ?? '1.0.0'}</Text>
        </Section>

        <Button title="Sign out" variant="secondary" icon={<LogOut size={18} color={colors.primary} />} onPress={confirmSignOut} />
      </View>
    </Screen>
  );
}
