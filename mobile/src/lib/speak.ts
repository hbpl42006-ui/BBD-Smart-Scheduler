// Speaks a class reminder aloud with the phone's text to speech (expo-speech), after the notification chime.
import * as Notifications from 'expo-notifications';
import * as Speech from 'expo-speech';
import { buildVoiceText, pickVoice, type VoiceInput, type VoiceLanguage } from './voice';

const CHIME_MS = 1400;   // let the notification sound finish first
const RATE = 0.9;
const recentlySpoken = new Map<string, number>();

/** Do Not Disturb (any filter other than "all") means no voice. Android reports 1 for normal. */
export async function doNotDisturbOn(): Promise<boolean> {
  try {
    const filter = (await Notifications.getPermissionsAsync()).android?.interruptionFilter;
    return typeof filter === 'number' && filter > 1;
  } catch {
    return false;
  }
}

export type SpeakResult = { spoken: boolean; language?: VoiceLanguage; hindiMissing?: boolean; reason?: string };

/** Speaks once per reminder id (a server push and the phone's own reminder for the same class do not both speak). */
export async function speakReminder(input: VoiceInput, language: VoiceLanguage, options: { id?: string; delayMs?: number; ignoreDnd?: boolean } = {}): Promise<SpeakResult> {
  const now = Date.now();
  if (options.id) {
    const last = recentlySpoken.get(options.id);
    if (last && now - last < 10 * 60_000) return { spoken: false, reason: 'already spoken' };
    recentlySpoken.set(options.id, now);
  }
  if (!options.ignoreDnd && (await doNotDisturbOn())) return { spoken: false, reason: 'do not disturb' };
  let voices: Speech.Voice[] = [];
  try { voices = await Speech.getAvailableVoicesAsync(); } catch { voices = []; }
  const choice = pickVoice(voices, language);
  const text = buildVoiceText(input, choice.language);
  await new Promise(resolve => setTimeout(resolve, options.delayMs ?? CHIME_MS));
  return new Promise(resolve => {
    try {
      Speech.speak(text, {
        language: choice.locale, voice: choice.identifier, rate: RATE,
        onDone: () => resolve({ spoken: true, language: choice.language, hindiMissing: choice.hindiMissing }),
        onStopped: () => resolve({ spoken: true, language: choice.language, hindiMissing: choice.hindiMissing }),
        onError: error => resolve({ spoken: false, reason: error.message }),
      });
    } catch (error) {
      resolve({ spoken: false, reason: (error as Error).message });
    }
  });
}

export async function hasHindiVoice() {
  try { return (await Speech.getAvailableVoicesAsync()).some(voice => voice.language.toLowerCase().startsWith('hi')); } catch { return false; }
}
