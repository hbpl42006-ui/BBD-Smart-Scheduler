import { AlarmClock, BellRing, ChevronDown, ChevronUp, Volume2 } from 'lucide-react-native';
import { useCallback, useEffect, useState } from 'react';
import { Alert, Linking, Pressable, Switch, View } from 'react-native';
import { useMyPage, useMyTemporary } from '@/api/hooks';
import { useAuth } from '@/auth/AuthContext';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Segments } from '@/components/ui/Segments';
import { Text } from '@/components/ui/Text';
import { useReminderSettings } from '@/hooks/useNotifications';
import { api, describeError } from '@/lib/client';
import { availableSounds, permissionState, pushStatus, registerPushToken, requestPermission, sendTestReminder, type PushStatus } from '@/lib/notifications';
import { usePrefs, type Prefs } from '@/lib/prefs';
import { planReminders, REMINDER_SOUNDS, reminderFor, type ReminderSound } from '@/lib/reminderPlan';
import { classesForDay } from '@/lib/schedule';
import { hasHindiVoice } from '@/lib/speak';
import { formatTime } from '@/lib/time';
import type { VoiceLanguage } from '@/lib/voice';
import { useTheme } from '@/theme/ThemeProvider';

const PUSH_TEXT: Record<PushStatus, string> = {
  registered: 'Server reminders are on for this phone.',
  'no-firebase': 'Server push is not set up in this app build yet. Reminders still come from this phone.',
  'no-permission': 'Notifications are off, so reminders cannot show.',
  offline: 'Could not reach the server. Reminders still come from this phone.',
  error: 'Could not register this phone for server push. Reminders still come from this phone.',
  unknown: 'Checking…',
};

function Line({ label, hint, value, onChange, disabled }: { label: string; hint?: string; value: boolean; onChange: (v: boolean) => void; disabled?: boolean }) {
  const { colors } = useTheme();
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12, opacity: disabled ? 0.45 : 1 }}>
      <View style={{ flex: 1, gap: 2 }}>
        <Text>{label}</Text>
        {hint ? <Text variant="caption" tone="muted">{hint}</Text> : null}
      </View>
      <Switch accessibilityLabel={label} value={value} onValueChange={onChange} disabled={disabled}
        trackColor={{ true: colors.primary, false: colors.border }} thumbColor={colors.card} />
    </View>
  );
}

/** A sample reminder for the test button: the next real class, or a demo class. */
export function useSampleReminder() {
  const { user } = useAuth();
  const page = useMyPage().data?.page;
  const plans = useMyTemporary().data?.plans;
  const name = page?.faculty.name ?? user?.faculty?.name ?? user?.display_name ?? '';
  return useCallback(() => {
    const next = planReminders(page, plans, new Date(), { leadMinutes: 0, quietDays: [], days: 8, facultyName: name })[0];
    if (next) return next;
    const any = page ? [0, 1, 2, 3, 4].flatMap(day => classesForDay(page, day))[0] : undefined;
    if (any) return reminderFor([any], new Date().toISOString().slice(0, 10), name);
    return reminderFor([{ key: 'demo', dayIndex: 0, slotIndex: 1, span: 1, start: '10:00', end: '11:00', sections: ['CSAI-2A'], code: 'DEMO',
      subject: 'Operating Systems', type: 'Theory', rooms: ['406'], online: false, labRoom: false, periods: 1, marker: '' }], new Date().toISOString().slice(0, 10), name);
  }, [page, plans, name]);
}

export function ReminderSettings() {
  const { colors } = useTheme();
  const { prefs, update } = usePrefs();
  const server = useReminderSettings();
  const sample = useSampleReminder();
  const [permission, setPermission] = useState<'granted' | 'denied' | 'undetermined'>('granted');
  const [push, setPush] = useState<PushStatus>('unknown');
  const [hindi, setHindi] = useState(true);
  const [sounds, setSounds] = useState<ReminderSound[] | null>(null);
  const [helpOpen, setHelpOpen] = useState(false);
  const [testing, setTesting] = useState(false);

  const refreshStatus = useCallback(async () => {
    setPermission(await permissionState().catch(() => 'granted' as const));
    setPush(await pushStatus());
  }, []);
  useEffect(() => {
    let alive = true;
    Promise.all([permissionState().catch(() => 'granted' as const), pushStatus(), hasHindiVoice(), availableSounds()]).then(([perm, status, hi, ready]) => {
      if (!alive) return;
      setPermission(perm); setPush(status); setHindi(hi); setSounds(ready);
    });
    return () => { alive = false; };
  }, []);

  const enabled = server.data?.class_reminders_enabled ?? prefs.remindersEnabled;
  const lead = (server.data?.lead_minutes ?? prefs.reminderMinutes) as Prefs['reminderMinutes'];
  const offline = !server.data;

  async function turnOnNotifications() {
    if (permission === 'denied') { await Linking.openSettings(); return; }
    if (await requestPermission()) await registerPushToken();
    await refreshStatus();
  }

  async function testNow() {
    setTesting(true);
    try {
      const result = await sendTestReminder(sample(), prefs);
      if (prefs.speakAloud && !result.spoken) {
        Alert.alert('Voice did not play', 'The notification was sent. See "Voice not working?" below for help.');
      }
    } catch (error) {
      Alert.alert('Test reminder failed', describeError(error));
    } finally {
      setTesting(false);
    }
  }

  async function testServer() {
    try {
      const { data } = await api.post('/me/notification-settings/test/');
      Alert.alert('Server push', data.sent ? 'Sent. It should arrive in a few seconds.' : data.configured ? 'This phone is not registered for push yet.' : 'Push is not configured on the server yet.');
    } catch (error) {
      Alert.alert('Server push', describeError(error));
    }
  }

  return (
    <Card style={{ gap: 16, padding: 16 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
        <BellRing size={18} color={colors.primary} /><Text variant="bodyStrong">Class reminders</Text>
      </View>

      {permission !== 'granted' && (
        <View style={{ backgroundColor: colors.soonBg, borderRadius: 12, padding: 12, gap: 8 }}>
          <Text style={{ color: colors.soon }}>Notifications are off for this app. Turn them on to get class reminders.</Text>
          <Button title={permission === 'denied' ? 'Open phone settings' : 'Turn on notifications'} variant="secondary" onPress={turnOnNotifications} />
        </View>
      )}

      <Line label="Remind me before each class" value={enabled} onChange={value => server.save({ class_reminders_enabled: value })} />
      <View style={{ gap: 8 }}>
        <Text variant="caption" tone="muted">MINUTES BEFORE THE CLASS</Text>
        <Segments<Prefs['reminderMinutes']> label="Minutes before the class" value={lead} disabled={!enabled}
          onChange={value => server.save({ lead_minutes: value })}
          options={[5, 10, 15, 30].map(m => ({ value: m as Prefs['reminderMinutes'], label: `${m} min` }))} />
      </View>
      <View style={{ gap: 8 }}>
        <Text variant="caption" tone="muted">SOUND</Text>
        <Segments<ReminderSound> label="Reminder sound" value={prefs.reminderSound} disabled={!enabled}
          onChange={value => update({ reminderSound: value })} options={REMINDER_SOUNDS.map(s => ({ value: s.value, label: s.label }))} />
        {sounds && !sounds.includes(prefs.reminderSound) && (
          <Text variant="caption" tone="muted">This sound comes with the next app update. Until then the phone&apos;s own sound is used.</Text>
        )}
      </View>

      <View style={{ height: 1, backgroundColor: colors.border }} />
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
        <Volume2 size={18} color={colors.primary} /><Text variant="bodyStrong">Speak aloud</Text>
      </View>
      <Line label="Phone reads the reminder aloud" hint="After the sound: time, section, subject and room. Not in Do Not Disturb."
        value={prefs.speakAloud} onChange={value => update({ speakAloud: value, voiceCardDone: true })} disabled={!enabled} />
      <Segments<VoiceLanguage> label="Voice language" value={prefs.voiceLanguage} disabled={!enabled || !prefs.speakAloud}
        onChange={value => update({ voiceLanguage: value })} options={[{ value: 'hi', label: 'हिंदी' }, { value: 'en', label: 'English' }]} />
      {prefs.voiceLanguage === 'hi' && !hindi && (
        <Text variant="caption" tone="muted">Hindi voice is not installed on this phone, so English will be used. See &quot;Voice not working?&quot; below.</Text>
      )}

      <View style={{ height: 1, backgroundColor: colors.border }} />
      <Line label={`Morning summary at ${formatTime(server.data?.digest_time ?? '07:30')}`} hint="Your classes of the day in one notification."
        value={server.data?.morning_digest_enabled ?? false} onChange={value => server.save({ morning_digest_enabled: value })} disabled={offline} />

      <Button title="Send a test reminder" icon={<AlarmClock size={18} color={colors.onPrimary} />} loading={testing} onPress={testNow} />
      <Text variant="caption" tone="muted">{PUSH_TEXT[push]}{offline ? ' Settings will sync when you are online.' : ''}</Text>
      {push === 'registered' && (
        <Pressable accessibilityRole="button" onPress={testServer} style={{ minHeight: 44, justifyContent: 'center' }}>
          <Text tone="primary">Test a push from the server</Text>
        </Pressable>
      )}

      <Pressable accessibilityRole="button" accessibilityState={{ expanded: helpOpen }} onPress={() => setHelpOpen(open => !open)}
        style={{ minHeight: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }}>
        <Text tone="primary">Voice not working?</Text>
        {helpOpen ? <ChevronUp size={18} color={colors.primary} /> : <ChevronDown size={18} color={colors.primary} />}
      </Pressable>
      {helpOpen && (
        <View style={{ gap: 6 }}>
          {[
            'Turn the media volume up. The voice uses media volume, not the ringtone.',
            'Do Not Disturb stops the voice. The notification still shows.',
            'For Hindi: Settings > search "Text-to-speech" > Speech Services by Google > Install voice data > Hindi (India).',
            'Settings > Apps > BBD Smart Scheduler > Battery > Unrestricted, so reminders are not delayed.',
            'Keep notifications on for this app, and "Class reminders" turned on in its notification settings.',
          ].map(tip => <Text key={tip} variant="caption" tone="muted">• {tip}</Text>)}
          <Button title="Open app settings" variant="ghost" onPress={() => Linking.openSettings()} />
        </View>
      )}
    </Card>
  );
}
