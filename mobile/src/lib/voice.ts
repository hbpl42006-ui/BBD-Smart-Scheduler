// Spoken class reminder text. Pure functions, so they are unit tested and work the same for a server push or a local reminder.
export type VoiceLanguage = 'hi' | 'en';
export type RoomType = 'classroom' | 'lab' | 'online';
export type VoiceInput = {
  facultyName?: string | null; // display name from the faculty profile, never hard coded
  time24: string;              // "14:00" or "14:00:00"
  sections: string[];          // ["CSAI-2A", "CSAI-2B"] for a combined class
  courseName: string;
  room?: string | null;        // "406", "Lab514"
  roomType: RoomType;
  isLabBlock?: boolean;        // practical over two periods
};

/** "CSAI-2A" -> "C S A I 2 A", so the voice reads the code letter by letter instead of guessing a word. */
export function spellCode(code: string): string {
  return code.replace(/[^A-Za-z0-9]+/g, ' ').trim()
    .split(/\s+/)
    .flatMap(part => part.match(/[A-Za-z]|\d+/g) ?? [])
    .join(' ');
}

function parseTime(time24: string) {
  const match = /^(\d{1,2}):(\d{2})/.exec(time24);
  if (!match) throw new Error(`Bad time: ${time24}`);
  return { hour: Number(match[1]), minute: Number(match[2]) };
}

/** 9 बजे, दोपहर 2 बजे, 10 बजकर 30 मिनट पर. 12 hour clock, no AM or PM. */
export function hindiTime(time24: string): string {
  const { hour, minute } = parseTime(time24);
  const h12 = hour % 12 || 12;
  const part = hour >= 12 && hour < 16 ? 'दोपहर ' : hour >= 16 && hour < 19 ? 'शाम ' : hour >= 19 ? 'रात ' : '';
  return minute ? `${part}${h12} बजकर ${minute} मिनट पर` : `${part}${h12} बजे`;
}

export function englishTime(time24: string): string {
  const { hour, minute } = parseTime(time24);
  const h12 = hour % 12 || 12;
  return `${minute ? `${h12}:${String(minute).padStart(2, '0')}` : h12} ${hour >= 12 ? 'PM' : 'AM'}`;
}

function joinList(items: string[], and: string) {
  return items.length <= 1 ? items.join('') : `${items.slice(0, -1).join(', ')} ${and} ${items[items.length - 1]}`;
}

/** "Lab514" -> "514", "LGF-011" -> "L G F 011". */
function roomWords(room: string) {
  const lab = /^lab[\s-]*(\d+)$/i.exec(room.trim());
  return lab ? lab[1] : /^\d+$/.test(room.trim()) ? room.trim() : spellCode(room);
}

export function buildVoiceText(input: VoiceInput, language: VoiceLanguage): string {
  const name = (input.facultyName ?? '').trim();
  const sections = input.sections.filter(Boolean).map(spellCode);
  const course = input.courseName.trim();
  const room = (input.room ?? '').trim();

  if (language === 'hi') {
    const where = input.roomType === 'online' ? 'ऑनलाइन है'
      : !room ? '' : input.roomType === 'lab' ? `लैब ${roomWords(room)} में` : `रूम ${roomWords(room)}`;
    const sectionText = sections.length ? ` ${joinList(sections, 'और')} में` : '';
    const parts = [`${name ? `${name}, ` : ''}आपकी क्लास ${hindiTime(input.time24)}${sectionText} ${course} की है`];
    if (where) parts.push(where);
    if (input.isLabBlock) parts.push('दो पीरियड');
    return parts.join(', ');
  }

  const parts = [`${name ? `${name}, your` : 'Your'} class starts at ${englishTime(input.time24)}`];
  if (sections.length) parts.push(`section ${joinList(sections, 'and')}`);
  if (course) parts.push(course);
  if (input.roomType === 'online') parts.push('online');
  else if (room) parts.push(input.roomType === 'lab' ? `lab ${roomWords(room)}` : `room ${roomWords(room)}`);
  if (input.isLabBlock) parts.push('two periods');
  return `${parts.join(', ')}.`;
}

/** Hindi when the phone has a hi-IN voice, otherwise English (en-IN if present). */
export function pickVoice(voices: { language: string; identifier: string }[], wanted: VoiceLanguage = 'hi') {
  const find = (prefix: string) => voices.find(voice => voice.language.toLowerCase().replace('_', '-').startsWith(prefix));
  if (wanted === 'hi') {
    const hindi = find('hi');
    if (hindi) return { language: 'hi' as const, locale: 'hi-IN', identifier: hindi.identifier };
  }
  const english = find('en-in') ?? find('en');
  return { language: 'en' as const, locale: 'en-IN', identifier: english?.identifier, hindiMissing: wanted === 'hi' };
}
