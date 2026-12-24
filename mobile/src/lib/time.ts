/** "13:00" or "13:00:00" -> "1:00 PM". Display only, never stored. */
export function formatTime(value?: string | null): string {
  const match = /^(\d{1,2}):(\d{2})/.exec(value ?? '');
  if (!match) return value ?? '';
  const hour = Number(match[1]);
  const suffix = hour >= 12 ? 'PM' : 'AM';
  return `${hour % 12 || 12}:${match[2]} ${suffix}`;
}

export const formatRange = (start?: string | null, end?: string | null) => `${formatTime(start)} - ${formatTime(end)}`;

/** Rewrites any HH:MM inside a sentence, for text that comes from the server. */
export const localizeTimes = (text?: string | null) => (text ?? '').replace(/\b([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?\b/g, (_all, h, m) => formatTime(`${h}:${m}`));
