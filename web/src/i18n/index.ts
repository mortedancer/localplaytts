import en from './en';
import ru from './ru';
import { DEFAULT_LOCALE, LOCALE_STORAGE_KEY, type Locale, type Messages } from './types';

export { DEFAULT_LOCALE, LOCALE_HEADER, LOCALE_STORAGE_KEY, LOCALES } from './types';
export type { Locale, Messages } from './types';

export const catalogs: Record<Locale, Messages> = { en, ru };

export function parseLocale(value: unknown): Locale {
  if (value == null) return DEFAULT_LOCALE;
  const raw = String(value).trim().toLowerCase().replace('_', '-');
  if (raw === 'ru' || raw.startsWith('ru-')) return 'ru';
  return DEFAULT_LOCALE;
}

export function readStoredLocale(): Locale {
  try {
    return parseLocale(localStorage.getItem(LOCALE_STORAGE_KEY));
  } catch {
    return DEFAULT_LOCALE;
  }
}

export function writeStoredLocale(locale: Locale): void {
  try {
    localStorage.setItem(LOCALE_STORAGE_KEY, locale);
  } catch {
    /* private mode */
  }
}

let active: Locale = DEFAULT_LOCALE;

export function getLocale(): Locale {
  return active;
}

export function applyDocumentLocale(locale: Locale): void {
  if (typeof document === 'undefined') return;
  document.documentElement.lang = locale === 'ru' ? 'ru' : 'en';
  document.title = locale === 'ru' ? '\u041F\u044C\u0435\u0441\u0430\u041E\u0437\u0432\u0443\u0447\u043A\u0430 \u2014 LocalPlayTTS' : 'LocalPlayTTS';
}

export function setActiveLocale(locale: Locale): void {
  active = locale;
  writeStoredLocale(locale);
  applyDocumentLocale(locale);
}

/** Interpolate `{name}` placeholders. Missing keys fall back to English, then the key. */
export function translate(locale: Locale, key: string, vars?: Record<string, string | number | null | undefined>): string {
  const table = catalogs[locale] || catalogs.en;
  let text = table[key] ?? catalogs.en[key] ?? key;
  if (vars) {
    text = text.replace(/\{(\w+)\}/g, (_, name: string) =>
      vars[name] != null ? String(vars[name]) : '',
    );
  }
  return text;
}

export function t(key: string, vars?: Record<string, string | number | null | undefined>): string {
  return translate(getLocale(), key, vars);
}

export function catalogKeys(locale: Locale): string[] {
  return Object.keys(catalogs[locale]).sort();
}

try {
  active = readStoredLocale();
  applyDocumentLocale(active);
} catch {
  active = DEFAULT_LOCALE;
}
