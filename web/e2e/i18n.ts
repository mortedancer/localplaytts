import type { TestInfo } from '@playwright/test';
import { catalogs, type Locale } from '../src/i18n';

/** Locale for this Playwright project (default en). */
export function e2eLocale(testInfo?: TestInfo): Locale {
  const name = testInfo?.project.name;
  if (name === 'ru' || name === 'en') return name;
  if (process.env.E2E_UI_LOCALE === 'ru') return 'ru';
  return 'en';
}

/** Visible catalog string for the current UI locale. */
export function ui(key: string, testInfo?: TestInfo): string {
  const loc = e2eLocale(testInfo);
  const table = (catalogs[loc] || catalogs.en) as Record<string, string>;
  return table[key] ?? (catalogs.en as Record<string, string>)[key] ?? key;
}
