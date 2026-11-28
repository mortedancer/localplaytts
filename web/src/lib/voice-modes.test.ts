import { describe, expect, it } from 'vitest';
import { isGarbleSuspect, linesWord, modeInfo, voiceProblem, voiceSummary, VOICE_MODE_LIST, LINE_STATUS_RU } from './voice-modes';
import { formatRuDateTime, formatRuTime } from './dates';

describe('pc-run-fixes-6 voice modes', () => {
  it('names the three modes in Russian with the technical name as a caption', () => {
    expect(VOICE_MODE_LIST.map((m) => m.title)).toEqual(['Готовый голос', 'Голос по образцу', 'Голос по описанию']);
    expect(VOICE_MODE_LIST.map((m) => m.tech)).toEqual(['CustomVoice', 'Base clone', 'VoiceDesign']);
    expect(modeInfo('base').id).toBe('clone');
    expect(modeInfo(undefined).id).toBe('custom_voice');
  });

  it('knows when a character has no voice (no silent first speaker)', () => {
    expect(voiceProblem({})).toBe('не выбран готовый голос');
    expect(voiceProblem({ mode: 'custom_voice', qwen_speaker: 'Vivian' })).toBeNull();
    expect(voiceProblem({ mode: 'clone' })).toBe('нет образца для клона');
    expect(voiceProblem({ mode: 'clone', reference_audio_path: 'audio/reference/x.wav' })).toBeNull();
    expect(voiceProblem({ mode: 'voice_design', voice_description: ' ' })).toBe('нет описания голоса');
    expect(voiceSummary({ mode: 'custom_voice', qwen_speaker: 'Ono_Anna' })).toBe('Готовый голос · Ono Anna');
    expect(voiceSummary({ mode: 'voice_design' })).toBe('Голос по описанию · нет описания голоса');
  });

  it('declines «строка»', () => {
    expect([1, 2, 5, 11, 21, 22, 25].map(linesWord)).toEqual(
      ['1 строка', '2 строки', '5 строк', '11 строк', '21 строка', '22 строки', '25 строк']);
  });

  it('translates statuses and spots a garble verdict', () => {
    expect(LINE_STATUS_RU.draft).toBe('черновик');
    expect(isGarbleSuspect({ status: 'error', params: { tts_check: [{ ok: false }] } })).toBe(true);
    expect(isGarbleSuspect({ status: 'error', params: { tts_error: 'qwen упал' } })).toBe(false);
    expect(isGarbleSuspect({ status: 'ready', params: { tts_check: [{ ok: false }] } })).toBe(false);
  });
});

describe('pc-run-fixes-6 dates are Moscow time', () => {
  it('converts the API UTC timestamps', () => {
    expect(formatRuDateTime('2026-11-27T13:15:00Z')).toBe('27 ноября 2026, 16:15');
    expect(formatRuDateTime('2026-12-31T22:30:00Z')).toBe('1 января 2027, 01:30');
    expect(formatRuTime('2026-11-27T13:24:05Z')).toBe('16:24:05');
  });
});
