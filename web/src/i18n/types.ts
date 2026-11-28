export type Locale = 'en' | 'ru';
export const LOCALES: Locale[] = ['en', 'ru'];
export const DEFAULT_LOCALE: Locale = 'en';
export const LOCALE_STORAGE_KEY = 'localplaytts.ui_locale';
export const LOCALE_HEADER = 'X-UI-Locale';

export type Messages = Record<string, string>;
