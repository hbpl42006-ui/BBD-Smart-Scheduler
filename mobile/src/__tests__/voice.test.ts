import { buildVoiceText, hindiTime, pickVoice, spellCode, type VoiceInput } from '@/lib/voice';

const base: VoiceInput = { facultyName: 'Sonu Kushwaha', time24: '10:00', sections: ['CSAI-2A'], courseName: 'Operating Systems', room: '406', roomType: 'classroom' };

test('the example from the brief, Hindi and English', () => {
  expect(buildVoiceText(base, 'hi')).toBe('Sonu Kushwaha, आपकी क्लास 10 बजे C S A I 2 A में Operating Systems की है, रूम 406');
  expect(buildVoiceText(base, 'en')).toBe('Sonu Kushwaha, your class starts at 10 AM, section C S A I 2 A, Operating Systems, room 406.');
});

test('Hindi times: 9, 10, 12, 2 PM, 10:30, no AM or PM', () => {
  expect(hindiTime('09:00')).toBe('9 बजे');
  expect(hindiTime('10:00')).toBe('10 बजे');
  expect(hindiTime('12:00')).toBe('दोपहर 12 बजे');
  expect(hindiTime('14:00')).toBe('दोपहर 2 बजे');
  expect(hindiTime('10:30')).toBe('10 बजकर 30 मिनट पर');
  expect(hindiTime('16:00')).toBe('शाम 4 बजे');
  expect(buildVoiceText({ ...base, time24: '14:00:00' }, 'en')).toContain('at 2 PM');
  expect(buildVoiceText({ ...base, time24: '10:30' }, 'en')).toContain('at 10:30 AM');
});

test('lab two period block, online class and combined sections', () => {
  const lab = { ...base, room: 'Lab514', roomType: 'lab' as const, isLabBlock: true };
  expect(buildVoiceText(lab, 'hi')).toBe('Sonu Kushwaha, आपकी क्लास 10 बजे C S A I 2 A में Operating Systems की है, लैब 514 में, दो पीरियड');
  expect(buildVoiceText(lab, 'en')).toBe('Sonu Kushwaha, your class starts at 10 AM, section C S A I 2 A, Operating Systems, lab 514, two periods.');
  const online = { ...base, room: null, roomType: 'online' as const };
  expect(buildVoiceText(online, 'hi')).toBe('Sonu Kushwaha, आपकी क्लास 10 बजे C S A I 2 A में Operating Systems की है, ऑनलाइन है');
  expect(buildVoiceText(online, 'en')).toContain('Operating Systems, online.');
  const combined = { ...base, sections: ['CSAI-2A', 'CSAI-2B'] };
  expect(buildVoiceText(combined, 'hi')).toContain('C S A I 2 A और C S A I 2 B में');
  expect(buildVoiceText(combined, 'en')).toContain('section C S A I 2 A and C S A I 2 B,');
});

test('missing name or room still reads naturally', () => {
  expect(buildVoiceText({ ...base, facultyName: '  ' }, 'hi')).toBe('आपकी क्लास 10 बजे C S A I 2 A में Operating Systems की है, रूम 406');
  expect(buildVoiceText({ ...base, facultyName: null }, 'en')).toBe('Your class starts at 10 AM, section C S A I 2 A, Operating Systems, room 406.');
  expect(buildVoiceText({ ...base, room: '' }, 'hi')).toBe('Sonu Kushwaha, आपकी क्लास 10 बजे C S A I 2 A में Operating Systems की है');
});

test('codes are spelled letter by letter', () => {
  expect(spellCode('CSAI-2A')).toBe('C S A I 2 A');
  expect(spellCode('CS 4F')).toBe('C S 4 F');
  expect(spellCode('MTCSAI-1')).toBe('M T C S A I 1');
});

test('Hindi voice when installed, English fallback with a flag otherwise', () => {
  expect(pickVoice([{ language: 'en-IN', identifier: 'e' }, { language: 'hi-IN', identifier: 'h' }])).toMatchObject({ language: 'hi', identifier: 'h' });
  expect(pickVoice([{ language: 'en_IN', identifier: 'e' }])).toMatchObject({ language: 'en', identifier: 'e', hindiMissing: true });
});
