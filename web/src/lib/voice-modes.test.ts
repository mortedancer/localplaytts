import { describe, expect, it, beforeEach, afterEach } from 'vitest';
import { isGarbleSuspect, linesWord, modeInfo, voiceProblem, voiceSummary, voiceModeList, lineStatusLabels } from './voice-modes';
import { formatRuDateTime, formatRuTime } from './dates';
import { setActiveLocale } from '@/i18n';

describe('pc-run-fixes-6 voice modes', () => {
  beforeEach(() => setActiveLocale('en'));
  afterEach(() => setActiveLocale('en'));

  it('names the three modes with the technical name as a caption', () => {
    expect(voiceModeList().map((m) => m.title)).toEqual(['Preset voice', 'Voice from a sample', 'Voice from a description']);
    expect(voiceModeList().map((m) => m.tech)).toEqual(['CustomVoice', 'Base clone', 'VoiceDesign']);
    expect(modeInfo('base').id).toBe('clone');
    expect(modeInfo(undefined).id).toBe('custom_voice');
    setActiveLocale('ru');
    expect(voiceModeList().map((m) => m.title)).toEqual(['Готовый голос', 'Голос по образцу', 'Голос по описанию']);
  });

  it('knows when a character has no voice (no silent first speaker)', () => {
    expect(voiceProblem({})).toBe('no preset voice selected');
    expect(voiceProblem({ mode: 'custom_voice', qwen_speaker: 'Vivian' })).toBeNull();
    expect(voiceProblem({ mode: 'clone' })).toBe('no sample for cloning');
    expect(voiceProblem({ mode: 'clone', reference_audio_path: 'audio/reference/x.wav' })).toBeNull();
    expect(voiceProblem({ mode: 'voice_design', voice_description: ' ' })).toBe('no voice description');
    expect(voiceSummary({ mode: 'custom_voice', qwen_speaker: 'Ono_Anna' })).toBe('Preset voice · Ono Anna');
    expect(voiceSummary({ mode: 'voice_design' })).toBe('Voice from a description · no voice description');
  });

  it('declines the word for line', () => {
    expect([1, 2, 5, 11, 21, 22, 25].map(linesWord)).toEqual(
      ['1 line', '2 lines', '5 lines', '11 lines', '21 lines', '22 lines', '25 lines']);
    setActiveLocale('ru');
    expect([1, 2, 5, 11, 21, 22, 25].map(linesWord)).toEqual(
      ['1 строка', '2 строки', '5 строк', '11 строк', '21 строка', '22 строки', '25 строк']);
  });

  it('translates statuses and spots a garble verdict', () => {
    expect(lineStatusLabels().draft).toBe('draft');
    setActiveLocale('ru');
    expect(lineStatusLabels().draft).toBe('черновик');
    expect(isGarbleSuspect({ status: 'error', params: { tts_check: [{ ok: false }] } })).toBe(true);
    expect(isGarbleSuspect({ status: 'error', params: { tts_error: 'qwen упал' } })).toBe(false);
    expect(isGarbleSuspect({ status: 'ready', params: { tts_check: [{ ok: false }] } })).toBe(false);
  });
});

describe('pc-run-fixes-6 dates are Moscow time', () => {
  afterEach(() => setActiveLocale('en'));

  it('converts the API UTC timestamps in English by default', () => {
    setActiveLocale('en');
    expect(formatRuDateTime('2026-11-27T13:15:00Z')).toBe('27 November 2026, 16:15');
    expect(formatRuDateTime('2026-12-31T22:30:00Z')).toBe('1 January 2027, 01:30');
    expect(formatRuTime('2026-11-27T13:24:05Z')).toBe('16:24:05');
  });

  it('formats the same instants in Russian when the locale is ru', () => {
    setActiveLocale('ru');
    expect(formatRuDateTime('2026-11-27T13:15:00Z')).toBe('27 ноября 2026, 16:15');
    expect(formatRuDateTime('2026-12-31T22:30:00Z')).toBe('1 января 2027, 01:30');
  });
});
