const MONTHS = [
  'января', 'февраля', 'марта', 'апреля', 'мая', 'июня',
  'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря',
];

/** pc-run-fixes-6: every date/time on screen is Moscow time (the API stores UTC «…Z»). */
export const APP_TIME_ZONE = 'Europe/Moscow';

function parts(iso: string): Record<string, string> | null {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const out: Record<string, string> = {};
  for (const p of new Intl.DateTimeFormat('en-GB', {
    timeZone: APP_TIME_ZONE, year: 'numeric', month: 'numeric', day: 'numeric',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
  }).formatToParts(d)) out[p.type] = p.value;
  return out;
}

export function formatRuDateTime(iso: string): string {
  const p = parts(iso);
  if (!p) return iso;
  return `${Number(p.day)} ${MONTHS[Number(p.month) - 1]} ${p.year}, ${p.hour}:${p.minute}`;
}

export function formatRuDate(iso: string): string {
  const p = parts(iso);
  if (!p) return iso;
  return `${Number(p.day)} ${MONTHS[Number(p.month) - 1]} ${p.year}`;
}

export function formatRuTime(iso: string): string {
  const p = parts(iso);
  if (!p) return iso;
  return `${p.hour}:${p.minute}:${p.second}`;
}
