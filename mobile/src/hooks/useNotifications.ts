import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import * as Notifications from 'expo-notifications';
import { useRouter } from 'expo-router';
import { useEffect, useRef } from 'react';
import { Alert, AppState } from 'react-native';
import { UNREAD_UPDATES_KEY, UPDATES_KEY, useMyPage, useMyTemporary } from '@/api/hooks';
import { useAuth } from '@/auth/AuthContext';
import { api } from '@/lib/client';
import {
  configureForegroundDisplay, permissionState, registerPushToken, requestPermission, scheduleClassReminders, setupChannels,
} from '@/lib/notifications';
import { readPrefs, usePrefs, writePrefs, type Prefs } from '@/lib/prefs';
import { planReminders, reminderData, routeFor, voiceFromData } from '@/lib/reminderPlan';
import { speakReminder } from '@/lib/speak';

export type ServerReminderSettings = {
  class_reminders_enabled: boolean; lead_minutes: 5 | 10 | 15 | 30; lead_choices: number[];
  morning_digest_enabled: boolean; digest_time: string; quiet_days: number[]; time_zone: string;
};

const SETTINGS_PATH = '/me/notification-settings/';

/** Server reminder settings, mirrored into the phone's prefs so the offline reminders follow them. */
export function useReminderSettings() {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ['notification-settings'],
    queryFn: async () => {
      const { data } = await api.get<ServerReminderSettings>(SETTINGS_PATH);
      await writePrefs({ remindersEnabled: data.class_reminders_enabled, reminderMinutes: data.lead_minutes, quietDays: data.quiet_days });
      return data;
    },
  });
  const mutation = useMutation({
    mutationFn: async (patch: Partial<ServerReminderSettings>) => (await api.patch<ServerReminderSettings>(SETTINGS_PATH, patch)).data,
    onMutate: async patch => { // the switch moves at once; the phone's reminders follow even before the server answers
      const local: Partial<Prefs> = {};
      if (patch.class_reminders_enabled !== undefined) local.remindersEnabled = patch.class_reminders_enabled;
      if (patch.lead_minutes !== undefined) local.reminderMinutes = patch.lead_minutes;
      if (patch.quiet_days !== undefined) local.quietDays = patch.quiet_days;
      await writePrefs(local);
      const previous = client.getQueryData<ServerReminderSettings>(['notification-settings']);
      if (previous) client.setQueryData(['notification-settings'], { ...previous, ...patch });
      return { previous };
    },
    onError: (_error, _patch, context) => { if (context?.previous) client.setQueryData(['notification-settings'], context.previous); },
    onSuccess: data => client.setQueryData(['notification-settings'], data),
  });
  return { ...query, save: mutation.mutate, saving: mutation.isPending, saveError: mutation.error };
}

/** One line on why, before Android shows its own permission question. False when the person says not now. */
function askWithReason(): Promise<boolean> {
  return new Promise(resolve => {
    Alert.alert('Allow notifications?', 'Get told at once when your timetable changes, and before each class.', [
      { text: 'Not now', style: 'cancel', onPress: () => resolve(false) },
      { text: 'Continue', onPress: () => resolve(true) },
    ], { cancelable: true, onDismiss: () => resolve(false) });
  });
}

/** After sign in: channels, permission (asked once, with a reason), push token, tap handling and foreground voice.
 * Saying no is fine: the Updates tab still lists every timetable change. */
export function useNotificationSetup(active: boolean) {
  const router = useRouter();
  const queries = useQueryClient();
  const lastResponse = Notifications.useLastNotificationResponse();
  const handled = useRef<string | null>(null);

  useEffect(() => {
    if (!active) return;
    let cancelled = false;
    configureForegroundDisplay();
    (async () => {
      await setupChannels().catch(() => undefined);
      const prefs = await readPrefs();
      if (!prefs.notificationsAsked) {
        await writePrefs({ notificationsAsked: true });
        const state = await permissionState().catch(() => 'undetermined');
        if (state === 'undetermined' && !cancelled && (await askWithReason())) await requestPermission().catch(() => false);
      }
      if (!cancelled) await registerPushToken();
    })();
    const tokenSub = Notifications.addPushTokenListener(token => { void registerPushToken(String(token.data)); });
    // The phone's own reminder fired while the app is open: speak it (a server push is spoken by the background task).
    const receivedSub = Notifications.addNotificationReceivedListener(notification => {
      if ((notification.request.content.data as Record<string, unknown> | undefined)?.type === 'timetable_changes') {
        void queries.invalidateQueries({ queryKey: UPDATES_KEY }); // a change arrived while the app is open: refresh the badge
        void queries.invalidateQueries({ queryKey: UNREAD_UPDATES_KEY });
      }
      const data = reminderData(notification.request.content.data);
      if (!data || data.type !== 'class_reminder' || data.source !== 'phone') return;
      void readPrefs().then(prefs => {
        if (prefs.speakAloud) void speakReminder(voiceFromData(data), prefs.voiceLanguage, { id: notification.request.identifier, delayMs: 900 });
      });
    });
    return () => { cancelled = true; tokenSub.remove(); receivedSub.remove(); };
  }, [active, queries]);

  // A tapped notification opens the right screen once.
  useEffect(() => {
    if (!active || !lastResponse) return;
    const id = lastResponse.notification.request.identifier;
    if (handled.current === id) return;
    handled.current = id;
    const data = reminderData(lastResponse.notification.request.content.data) ?? (lastResponse.notification.request.content.data as Record<string, unknown>);
    router.push(routeFor(data) as never);
  }, [active, lastResponse, router]);
}

/** Keeps the next 7 days of reminders scheduled on the phone from the cached timetable. */
export function useReminderScheduler(active: boolean) {
  const { user } = useAuth();
  const page = useMyPage().data?.page;
  const plans = useMyTemporary().data?.plans;
  const { prefs, ready } = usePrefs();
  const facultyName = page?.faculty.name ?? user?.faculty?.name ?? user?.display_name ?? '';

  useEffect(() => {
    if (!active || !ready || !page) return;
    const run = () => {
      const planned = planReminders(page, plans, new Date(), { leadMinutes: prefs.reminderMinutes, quietDays: prefs.quietDays, facultyName });
      void scheduleClassReminders(planned, prefs).catch(() => undefined);
    };
    run();
    const sub = AppState.addEventListener('change', state => { if (state === 'active') run(); });
    return () => sub.remove();
  }, [active, ready, page, plans, prefs, facultyName]);
}

/** Everything notification related that runs while a faculty member is signed in. Renders nothing. */
export function NotificationsBridge() {
  useNotificationSetup(true);
  useReminderScheduler(true);
  useReminderSettings();
  return null;
}
