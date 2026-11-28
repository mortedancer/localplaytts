import { getLocale } from '@/i18n';
export function formatUsd(n: number, digits = 2): string {
  const sign = n < 0 ? '-' : '';
  return `${sign}$${Math.abs(n).toFixed(digits)}`;
}

export function formatUsdPrecise(n: number): string {
  const abs = Math.abs(n);
  const digits = abs !== 0 && abs < 0.1 ? 3 : 2;
  return formatUsd(n, digits);
}

export function formatTokens(n: number): string {
  const tag = getLocale() === 'ru' ? 'ru-RU' : 'en-US';
  return new Intl.NumberFormat(tag).format(Math.round(n));
}

export function formatClock(totalSec: number, decimals = 0): string {
  const safe = Math.max(0, totalSec);
  const m = Math.floor(safe / 60);
  const s = safe - m * 60;
  if (decimals <= 0) {
    return `${m}:${String(Math.floor(s)).padStart(2, '0')}`;
  }
  const body = s.toFixed(decimals);
  const [int, frac] = body.split('.');
  return `${String(m).padStart(2, '0')}:${int.padStart(2, '0')}.${frac}`;
}

export function formatTimecode(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

export function clamp(n: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, n));
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return '?';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[1][0]).toUpperCase();
}

/** Linear amplitude (0–1, default 1) to dB for mixer labels. */
export function linearToDb(linear: number): number {
  if (linear <= 0) return -60;
  return 20 * Math.log10(linear);
}

export function dbToLinear(db: number): number {
  return Math.pow(10, db / 20);
}

export function maskKey(): string {
  return '••••••••••••••••';
}
