import { Volume2 } from 'lucide-react-native';
import { useState } from 'react';
import { Alert, View } from 'react-native';
import { useSampleReminder } from '@/components/ReminderSettings';
import { Button } from '@/components/ui/Button';
import { Text } from '@/components/ui/Text';
import { usePrefs } from '@/lib/prefs';
import { speakReminder } from '@/lib/speak';
import { radius } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';

/** One time card on Home: should the phone speak class reminders? Voice stays ON unless the faculty member says no. */
export function VoiceCard() {
  const { colors } = useTheme();
  const { prefs, update, ready } = usePrefs();
  const sample = useSampleReminder();
  const [playing, setPlaying] = useState(false);
  if (!ready || prefs.voiceCardDone || !prefs.remindersEnabled) return null;

  async function test() {
    setPlaying(true);
    const result = await speakReminder(sample().voice, prefs.voiceLanguage, { delayMs: 0, ignoreDnd: true });
    setPlaying(false);
    if (!result.spoken) Alert.alert('Voice did not play', 'Turn the media volume up and try again. Profile > Class reminders has more help.');
    else if (result.hindiMissing) Alert.alert('Hindi voice not installed', 'English was used. You can install Hindi in the phone\'s Text-to-speech settings, or choose English in Profile.');
  }

  return (
    <View accessibilityRole="summary" style={{ backgroundColor: colors.theoryBg, borderRadius: radius.card, padding: 16, gap: 12 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
        <Volume2 size={20} color={colors.theory} />
        <Text variant="bodyStrong" style={{ flex: 1, color: colors.theory }}>Phone bolkar class yaad dilaye?</Text>
      </View>
      <Text variant="small" tone="muted">
        {prefs.reminderMinutes} minutes before each class the phone plays a sound and then says the time, section, subject and room, in Hindi or English.
      </Text>
      <View style={{ flexDirection: 'row', gap: 8 }}>
        <View style={{ flex: 1 }}><Button title="Test voice" variant="secondary" loading={playing} onPress={test} /></View>
        <View style={{ flex: 1 }}><Button title="Yes, keep on" onPress={() => update({ speakAloud: true, voiceCardDone: true })} /></View>
      </View>
      <Button title="No, only the sound" variant="ghost" onPress={() => update({ speakAloud: false, voiceCardDone: true })} />
    </View>
  );
}
