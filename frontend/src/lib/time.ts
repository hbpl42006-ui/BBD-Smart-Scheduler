// The one place on the web that turns a clock time into text for people: 12 hour with AM/PM.
// Only for display. Times stay as "HH:MM" in data and in every calculation.

/** "09:00" or "13:00:00" -> "9:00 AM" / "1:00 PM". Anything that is not a time is returned as it is. */
export function formatTime(value?: unknown): string {
  const text = value == null ? '' : String(value);
  const match = /^(\d{1,2}):(\d{2})(?::\d{2})?$/.exec(text.trim());
  if (!match) return text;
  const hour = Number(match[1]);
  return `${(hour + 11) % 12 + 1}:${match[2]} ${hour < 12 ? 'AM' : 'PM'}`;
}

export const formatRange = (start?: unknown, end?: unknown) => `${formatTime(start)} - ${formatTime(end)}`;

const CLOCK = /(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?(?![\d:])/g;
/** Rewrite every 24 hour time inside a label or sentence: "09:00-10:00" -> "9:00 AM - 10:00 AM". */
export function localizeTimes(text?: unknown): string {
  return (text == null ? '' : String(text)).replace(CLOCK, (_all, hour: string, minute: string) => formatTime(`${hour}:${minute}`)).replace(/(AM|PM)-(\d)/g, '$1 - $2');
}

/** A time slot as text. Uses its start and end when it has them, otherwise rewrites its label. */
export function slotLabel(slot: { label?: string; start_time?: string; end_time?: string }): string {
  return slot.start_time && slot.end_time ? formatRange(slot.start_time, slot.end_time) : localizeTimes(slot.label);
}

/** A date and time for people, always 12 hour ("23 Dec 2026, 3:45 PM"), whatever the browser's language. */
export function formatDateTime(value?: string | number | Date | null): string {
  if (!value) return '';
  return new Date(value).toLocaleString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit', hour12: true });
}
