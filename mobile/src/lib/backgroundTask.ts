// Runs when a push arrives, also with the app closed (expo-task-manager loads the JS bundle headless).
// Must be imported from the entry file (index.ts) so the task is defined before Android delivers the message.
import * as Notifications from 'expo-notifications';
import * as TaskManager from 'expo-task-manager';
import { handleReminderData } from './notifications';
import { readPrefs } from './prefs';
import { reminderData } from './reminderPlan';

export const PUSH_TASK = 'bbd-push-received';

TaskManager.defineTask<Notifications.NotificationTaskPayload>(PUSH_TASK, async ({ data }) => {
  try {
    if (!data || 'actionIdentifier' in data) return Notifications.BackgroundNotificationTaskResult.NoData; // taps are handled by the app
    const reminder = reminderData(data);
    if (!reminder || reminder.type !== 'class_reminder') return Notifications.BackgroundNotificationTaskResult.NoData;
    const prefs = await readPrefs();
    if (!prefs.remindersEnabled && reminder.test !== 'true') return Notifications.BackgroundNotificationTaskResult.NoData;
    await handleReminderData(reminder, prefs); // shows the notification (chime), then speaks; if speech fails the notification stays
    return Notifications.BackgroundNotificationTaskResult.NewData;
  } catch {
    return Notifications.BackgroundNotificationTaskResult.Failed;
  }
});

Notifications.registerTaskAsync(PUSH_TASK).catch(() => undefined);
