import { describe, expect, it } from 'vitest';
import { catalogs, DEFAULT_LOCALE, parseLocale, translate } from './index';

describe('i18n catalogs', () => {
  it('en and ru have the same non-empty keys', () => {
    const en = Object.keys(catalogs.en).sort();
    const ru = Object.keys(catalogs.ru).sort();
    expect(ru).toEqual(en);
    expect(en.length).toBeGreaterThan(0);
    for (const key of en) {
      expect(catalogs.en[key].trim(), key).not.toBe('');
      expect(catalogs.ru[key].trim(), key).not.toBe('');
    }
  });

  it('defaults to English', () => {
    expect(DEFAULT_LOCALE).toBe('en');
    expect(parseLocale(undefined)).toBe('en');
    expect(parseLocale('')).toBe('en');
    expect(parseLocale('fr')).toBe('en');
    expect(parseLocale('ru-RU')).toBe('ru');
    expect(translate('en', 'app.wordmark')).toBe('LocalPlayTTS');
    expect(translate('ru', 'app.wordmark')).toBe('ПьесаОзвучка');
    expect(translate('en', 'missing.key')).toBe('missing.key');
  });
});
