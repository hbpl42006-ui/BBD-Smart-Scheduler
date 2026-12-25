// Push notifications and class reminders on the phone (expo-notifications, development or release build only).
//
// - Channels: timetable updates, and one class reminder channel per sound (Android channel sounds cannot change later).
// - Push token: registered with /me/devices/ after sign in, removed on sign out. Needs google-services.json in the build.
// - The phone schedules its own reminders for the next 7 days from the cached timetable (works offline).
//   A server reminder push for the same class uses the same id, so only one notification shows and the voice speaks once.
import AsyncStorage from '@react-native-async-storage/async-storage';
import Constants from 'expo-constants';
import * as Device from 'expo-device';
import * as Notifications from 'expo-notifications';
import { AndroidImportance, AndroidNotificationVisibility } from 'expo-notifications';
import { Platform } from 'react-native';
import { api } from './client';
import type { Prefs } from './prefs';
import { REMINDER_SOUNDS, reminderChannel, reminderId, TIMETABLE_CHANNEL, voiceFromData, type PlannedReminder, type ReminderSound } from './reminderPlan';
import { speakReminder } from './speak';

const TOKEN_KEY = 'push_token';
const STATUS_KEY = 'push_status';
const SIGNATURE_KEY = 'reminder_signature';
const SERVER_DEFAULT_REMINDER_CHANNEL = 'class-reminders-v1';
/** Timetable change notices from the server. A NEW id (high importance); the old 'Timetable updates' channel stays as it is,
 * because Android never lets an app change a channel's importance after it is made. */
export const CHANGES_CHANNEL = 'timetable_changes';

export type PushStatus = 'registered' | 'no-permission' | 'no-firebase' | 'offline' | 'error' | 'unknown';

export function configureForegroundDisplay() {
  Notifications.setNotificationHandler({
    handleNotification: async () => ({ shouldShowBanner: true, shouldShowList: true, shouldPlaySound: true, shouldSetBadge: false }),
  });
}

const soundFile = (sound: ReminderSound) => REMINDER_SOUNDS.find(item => item.value === sound)?.file;
const MISSING_SOUNDS_KEY = 'missing_sounds';

/** Sounds this installed build does not contain (the build before the sound files were added). */
async function missingSounds(): Promise<ReminderSound[]> {
  try { return JSON.parse((await AsyncStorage.getItem(MISSING_SOUNDS_KEY)) ?? '[]'); } catch { return []; }
}

/** The channel to post a reminder on: the chosen sound, or the phone's default sound if this build lacks the file. */
export async function channelFor(sound: ReminderSound) {
  return (await missingSounds()).includes(sound) ? reminderChannel('default') : reminderChannel(sound);
}

export async function availableSounds(): Promise<ReminderSound[]> {
  const missing = await missingSounds();
  return REMINDER_SOUNDS.map(item => item.value).filter(value => !missing.includes(value));
}

/** Does this build contain the sound file? Checked on a throwaway channel, because a real channel made without its
 * sound would stay silent for ever (Android channels keep their first sound, even after delete and re-create). */
async function soundIsBundled(file: string) {
  const probe = `probe-${file.replace(/\W/g, '')}-${Date.now()}`;
  try {
    const made = await Notifications.setNotificationChannelAsync(probe, { name: 'Sound check', importance: AndroidImportance.LOW, sound: file });
    return Boolean(made?.sound);
  } catch {
    return false;
  } finally {
    await Notifications.deleteNotificationChannelAsync(probe).catch(() => undefined);
  }
}

export async function setupChannels() {
  if (Platform.OS !== 'android') return;
  // No "sound" key means the phone's default notification sound ("default" as a file name would mean silence).
  await Notifications.setNotificationChannelAsync(TIMETABLE_CHANNEL, {
    name: 'Timetable updates', description: 'A new timetable or a temporary change to your classes.',
    importance: AndroidImportance.DEFAULT,
  });
  await Notifications.setNotificationChannelAsync(CHANGES_CHANNEL, {
    name: 'Timetable changes', description: 'Your own classes moved, changed room, or were added or removed.',
    importance: AndroidImportance.HIGH, vibrationPattern: [0, 250, 150, 250], lockscreenVisibility: AndroidNotificationVisibility.PUBLIC,
  });
  await Notifications.setNotificationChannelAsync(SERVER_DEFAULT_REMINDER_CHANNEL, {
    name: 'Class reminders', importance: AndroidImportance.HIGH, vibrationPattern: [0, 250, 150, 250],
  });
  const existing = new Set((await Notifications.getNotificationChannelsAsync().catch(() => [])).map(channel => channel.id));
  const missing: ReminderSound[] = [];
  for (const sound of REMINDER_SOUNDS) {
    const id = reminderChannel(sound.value);
    if (sound.file && !existing.has(id) && !(await soundIsBundled(sound.file))) { missing.push(sound.value); continue; }
    await Notifications.setNotificationChannelAsync(id, {
      name: `Class reminders (${sound.label} sound)`, description: 'A few minutes before each class.',
      importance: AndroidImportance.HIGH, vibrationPattern: [0, 250, 150, 250],
      lockscreenVisibility: AndroidNotificationVisibility.PUBLIC, ...(sound.file ? { sound: sound.file } : {}),
    });
  }
  await AsyncStorage.setItem(MISSING_SOUNDS_KEY, JSON.stringify(missing)).catch(() => undefined);
}

export async function permissionState(): Promise<'granted' | 'denied' | 'undetermined'> {
  const { status } = await Notifications.getPermissionsAsync();
  return status as 'granted' | 'denied' | 'undetermined';
}

export async function requestPermission() {
  const { status } = await Notifications.requestPermissionsAsync();
  return status === 'granted';
}

export async function pushStatus(): Promise<PushStatus> {
  return ((await AsyncStorage.getItem(STATUS_KEY)) as PushStatus | null) ?? 'unknown';
}

/** Gets this phone's FCM token and registers it for the signed-in faculty member. Never throws. */
export async function registerPushToken(token?: string): Promise<PushStatus> {
  let status: PushStatus;
  try {
    if ((await permissionState()) !== 'granted') status = 'no-permission';
    else {
      const value = token ?? (await Notifications.getDevicePushTokenAsync()).data;
      await api.post('/me/devices/', {
        token: String(value), platform: Platform.OS === 'ios' ? 'ios' : 'android',
        app_version: Constants.expoConfig?.version ?? '', device_name: Device.modelName ?? '',
      });
      await AsyncStorage.setItem(TOKEN_KEY, String(value));
      status = 'registered';
    }
  } catch (error) {
    const text = String((error as Error)?.message ?? error);
    status = /firebase|FCM|google-services|SERVICE_NOT_AVAILABLE/i.test(text) ? 'no-firebase'
      : /network|timeout/i.test(text) ? 'offline' : 'error';
  }
  await AsyncStorage.setItem(STATUS_KEY, status).catch(() => undefined);
  return status;
}

/** Sign out: this phone stops getting pushes for the account. Best effort, a few seconds at most. */
export async function unregisterPushToken() {
  const token = await AsyncStorage.getItem(TOKEN_KEY);
  if (token) {
    await Promise.race([api.post('/me/devices/unregister/', { token }).catch(() => undefined), new Promise(resolve => setTimeout(resolve, 4000))]);
  }
  await AsyncStorage.multiRemove([TOKEN_KEY, STATUS_KEY, SIGNATURE_KEY]).catch(() => undefined);
  await cancelClassReminders();
}

export async function cancelClassReminders() {
  const scheduled = await Notifications.getAllScheduledNotificationsAsync().catch(() => []);
  await Promise.all(scheduled.filter(item => item.identifier.startsWith('class-'))
    .map(item => Notifications.cancelScheduledNotificationAsync(item.identifier).catch(() => undefined)));
}

/** Replaces the phone's scheduled class reminders with `planned` (skips the work when nothing changed). */
export async function scheduleClassReminders(planned: PlannedReminder[], prefs: Prefs) {
  const wanted = prefs.remindersEnabled ? planned : [];
  const signature = JSON.stringify([prefs.reminderSound, wanted.map(item => [item.id, item.fireAt.getTime(), item.body])]);
  if ((await AsyncStorage.getItem(SIGNATURE_KEY)) === signature) return wanted.length;
  await cancelClassReminders();
  const channelId = await channelFor(prefs.reminderSound);
  for (const item of wanted) {
    await Notifications.scheduleNotificationAsync({
      identifier: item.id,
      content: { title: item.title, body: item.body, data: item.data, sound: soundFile(prefs.reminderSound) ?? true, priority: Notifications.AndroidNotificationPriority.MAX },
      trigger: { type: Notifications.SchedulableTriggerInputTypes.DATE, date: item.fireAt, channelId },
    }).catch(() => undefined);
  }
  await AsyncStorage.setItem(SIGNATURE_KEY, signature).catch(() => undefined);
  return wanted.length;
}

/** A reminder that arrived as a server push (data only): show it unless the phone's own one is already showing, then speak. */
export async function handleReminderData(data: Record<string, string>, prefs: Prefs, options: { speak?: boolean } = {}) {
  const id = reminderId(data.date ?? '', data.time_24h ?? '');
  const showing = await Notifications.getPresentedNotificationsAsync().catch(() => []);
  if (!showing.some(item => item.request.identifier === id)) {
    await Notifications.cancelScheduledNotificationAsync(id).catch(() => undefined); // the server was first: drop the phone's copy
    await Notifications.scheduleNotificationAsync({
      identifier: id,
      content: { title: data.title || 'Class reminder', body: data.body ?? '', data: { ...data, source: data.source ?? 'server' },
        sound: soundFile(prefs.reminderSound) ?? true, priority: Notifications.AndroidNotificationPriority.MAX },
      trigger: { channelId: await channelFor(prefs.reminderSound) },
    });
  }
  if (options.speak !== false && prefs.speakAloud) {
    return speakReminder(voiceFromData(data), prefs.voiceLanguage, { id });
  }
  return { spoken: false, reason: 'voice off' };
}

/** "Test reminder" button: a real notification in a few seconds with the chosen sound, then the voice. */
export async function sendTestReminder(item: Omit<PlannedReminder, 'fireAt'>, prefs: Prefs, seconds = 3) {
  const id = `test-${Date.now()}`;
  await Notifications.scheduleNotificationAsync({
    identifier: id,
    content: { title: item.title, body: item.body, data: { ...item.data, test: 'true' }, sound: soundFile(prefs.reminderSound) ?? true },
    trigger: { type: Notifications.SchedulableTriggerInputTypes.TIME_INTERVAL, seconds, channelId: await channelFor(prefs.reminderSound) },
  });
  if (!prefs.speakAloud) return { spoken: false, reason: 'voice off' };
  return speakReminder(item.voice, prefs.voiceLanguage, { delayMs: seconds * 1000 + 1400, ignoreDnd: true });
}
