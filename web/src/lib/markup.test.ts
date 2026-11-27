import { describe, expect, it } from 'vitest';
import { tokenizeMarkup, tokenClassName } from './markup';

function kinds(text: string) {
  return tokenizeMarkup(text).map((t) => t.kind);
}

function ofKind(text: string, kind: string) {
  return tokenizeMarkup(text).filter((t) => t.kind === kind).map((t) => t.raw);
}

describe('tokenizeMarkup', () => {
  it('returns empty array for empty input', () => {
    expect(tokenizeMarkup('')).toEqual([]);
  });

  it('treats plain text as a single text token', () => {
    const tokens = tokenizeMarkup('Пришёл наконец-то ты пришёл.');
    expect(tokens).toHaveLength(1);
    expect(tokens[0].kind).toBe('text');
    expect(tokens[0].raw).toBe('Пришёл наконец-то ты пришёл.');
  });

  it('highlights a character name followed by a colon', () => {
    const tokens = tokenizeMarkup('Раневская: Пришёл... Наконец-то ты пришёл.');
    expect(tokens[0].kind).toBe('character');
    expect(tokens[0].raw).toBe('Раневская:');
    expect(tokens.some((t) => t.kind === 'text' && t.raw.includes('Пришёл'))).toBe(true);
  });

  it('highlights [эмоция] brackets', () => {
    expect(ofKind('Раневская: [устало, сквозь слёзы] Пришёл.', 'emotion')).toEqual([
      '[устало, сквозь слёзы]',
    ]);
  });

  it('classifies [шёпотом] as whisper, not emotion', () => {
    expect(ofKind('Скажи [шёпотом] это', 'whisper')).toEqual(['[шёпотом]']);
    expect(ofKind('Скажи [шёпотом] это', 'emotion')).toEqual([]);
  });

  it('highlights combining-acute stress (за́мок)', () => {
    const word = 'за' + '\u0301' + 'мок';
    const tokens = tokenizeMarkup(`Это не ${word}, а замок.`);
    expect(ofKind(`Это не ${word}, а замок.`, 'stress')).toEqual([word]);
    expect(tokens.some((t) => t.kind === 'text' && t.raw.includes('а замок'))).toBe(true);
  });

  it('highlights plus-notation stress (зам+ок)', () => {
    expect(ofKind('Это зам+ок, не замок.', 'stress')).toEqual(['зам+ок']);
  });

  it('highlights <break:800ms> and pause tags', () => {
    expect(ofKind('Жди. <break:800ms> Дальше.', 'break')).toEqual(['<break:800ms>']);
    expect(ofKind('</> [пауза:1.2]', 'pause_tag')).toEqual(['</> [пауза:1.2]']);
    expect(ofKind('[пауза:0.8]', 'pause_tag')).toEqual(['[пауза:0.8]']);
  });

  it('highlights instruct: lines', () => {
    expect(ofKind('instruct: говори тихо и грустно', 'instruct')[0]).toMatch(/^instruct:/);
  });

  it('highlights <rate:0.85>, <emphasis> and <whisper>', () => {
    const text = '<rate:0.85> Держи <emphasis>это</emphasis> <whisper>тихо</whisper>';
    expect(ofKind(text, 'rate')).toEqual(['<rate:0.85>']);
    expect(ofKind(text, 'emphasis')).toEqual(['<emphasis>', '</emphasis>']);
    expect(ofKind(text, 'whisper')).toEqual(['<whisper>', '</whisper>']);
  });

  it('highlights // note: comments', () => {
    expect(ofKind('Текст // note: не читать вслух', 'note')).toEqual(['// note: не читать вслух']);
  });

  it('highlights ellipsis as a pause marker', () => {
    expect(ofKind('Пришёл... Наконец.', 'ellipsis')).toEqual(['...']);
    expect(ofKind('Пришёл… Наконец.', 'ellipsis')).toEqual(['…']);
  });

  it('does not drop surrounding text when several marks are mixed', () => {
    const text = 'Раневская: [тихо] Я так устала... // note: вздох';
    const tokens = tokenizeMarkup(text);
    expect(tokens.map((t) => t.raw).join('')).toBe(text);
    expect(kinds(text)).toEqual([
      'character',
      'text',
      'emotion',
      'text',
      'ellipsis',
      'text',
      'note',
    ]);
  });

  it('covers a full §2.4 example line', () => {
    const text =
      'Раневская: [устало] Это не зам+ок, а за' +
      '\u0301' +
      'мок. <break:800ms> instruct: тише <rate:0.85> <emphasis>нет</emphasis> [шёпотом] // note: пауза';
    const k = kinds(text);
    expect(k).toContain('character');
    expect(k).toContain('emotion');
    expect(k).toContain('stress');
    expect(k).toContain('break');
    expect(k).toContain('instruct');
    expect(k).toContain('rate');
    expect(k).toContain('emphasis');
    expect(k).toContain('whisper');
    expect(k).toContain('note');
    expect(tokenizeMarkup(text).map((t) => t.raw).join('')).toBe(text);
  });

  it('assigns a CSS class for every kind', () => {
    expect(tokenClassName('stress')).toBe('mk mk-stress');
    expect(tokenClassName('emotion')).toBe('mk mk-emotion');
  });
});
