import { getLocale, type Locale } from '@/i18n';

/** pc-run-fixes-6: every date/time on screen is Moscow time (the API stores UTC «…Z»). */
export const APP_TIME_ZONE = 'Europe/Moscow';

function localeTag(locale?: Locale): string {
  return (locale ?? getLocale()) === 'ru' ? 'ru-RU' : 'en-GB';
}

/** Format like "27 November 2026, 16:15" (en-GB) or "27 November 2026, 16:15" (ru-RU). */
export function formatAppDateTime(iso: string, locale?: Locale): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const parts: Record<string, string> = {};
  for (const p of new Intl.DateTimeFormat(localeTag(locale), {
    timeZone: APP_TIME_ZONE, year: 'numeric', month: 'long', day: 'numeric',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).formatToParts(d)) parts[p.type] = p.value;
  return `${Number(parts.day)} ${parts.month} ${parts.year}, ${parts.hour}:${parts.minute}`;
}

export function formatAppDate(iso: string, locale?: Locale): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const parts: Record<string, string> = {};
  for (const p of new Intl.DateTimeFormat(localeTag(locale), {
    timeZone: APP_TIME_ZONE, year: 'numeric', month: 'long', day: 'numeric',
  }).formatToParts(d)) parts[p.type] = p.value;
  return `${Number(parts.day)} ${parts.month} ${parts.year}`;
}

export function formatAppTime(iso: string, _locale?: Locale): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const parts: Record<string, string> = {};
  for (const p of new Intl.DateTimeFormat('en-GB', {
    timeZone: APP_TIME_ZONE, hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
  }).formatToParts(d)) parts[p.type] = p.value;
  return `${parts.hour}:${parts.minute}:${parts.second}`;
}

/** Locale-aware aliases kept for existing imports. */
export const formatRuDateTime = formatAppDateTime;
export const formatRuDate = formatAppDate;
export const formatRuTime = formatAppTime;
