import { t as tu } from '@/i18n';
/** Derive spend charts from XAIRequestLog rows (actual_cost, else estimated_cost). */

export interface SpendEntry {
  actual_cost?: number | null;
  estimated_cost?: number | null;
  timestamp?: string;
  mode?: string;
}

export function entryCost(row: SpendEntry): number {
  if (row.actual_cost != null && !Number.isNaN(Number(row.actual_cost))) {
    return Number(row.actual_cost);
  }
  const est = Number(row.estimated_cost ?? 0);
  return Number.isNaN(est) ? 0 : est;
}

export function parseLogDate(raw?: string): Date | null {
  if (!raw) return null;
  const d = new Date(raw);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function spendByDay(logs: SpendEntry[], days: number, now = new Date()): { day: string; usd: number }[] {
  const out: { day: string; usd: number }[] = [];
  for (let i = days - 1; i >= 0; i--) {
    const d = new Date(now);
    d.setHours(0, 0, 0, 0);
    d.setDate(d.getDate() - i);
    const key = d.toISOString().slice(0, 10);
    const usd = logs.reduce((s, row) => {
      const ts = parseLogDate(row.timestamp);
      if (!ts) return s;
      const local = new Date(ts);
      local.setHours(0, 0, 0, 0);
      return local.getTime() === d.getTime() ? s + entryCost(row) : s;
    }, 0);
    const label = d.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' });
    out.push({ day: label, usd, key } as { day: string; usd: number });
  }
  return out;
}

const MODE_META: Record<string, { label: string; color: string }> = {
  'format-only': { label: tu('s.b9563c38ab'), color: '#a78bfa' },
  stress: { label: tu('s.0f92faf5f2'), color: '#67e8f9' },
  emotion: { label: tu('s.09ba471fba'), color: '#fbbf24' },
  full: { label: tu('s.fc92aebd2b'), color: '#f472b6' },
  'selection-only': { label: tu('s.473a29d8f6'), color: '#86efac' },
};

export function modeShare(logs: SpendEntry[]): { mode: string; label: string; color: string; pct: number; usd: number }[] {
  const totals = new Map<string, number>();
  let sum = 0;
  for (const row of logs) {
    const c = entryCost(row);
    const mode = row.mode || 'full';
    totals.set(mode, (totals.get(mode) || 0) + c);
    sum += c;
  }
  if (sum <= 0) return [];
  return [...totals.entries()].map(([mode, usd]) => ({
    mode,
    label: MODE_META[mode]?.label ?? mode,
    color: MODE_META[mode]?.color ?? '#94a3b8',
    pct: Math.round((usd / sum) * 100),
    usd,
  }));
}

export function monthSpend(logs: SpendEntry[], now = new Date()): { total: number; points: number[]; from: Date; to: Date } {
  const from = new Date(now.getFullYear(), now.getMonth(), 1);
  const to = new Date(now.getFullYear(), now.getMonth() + 1, 1);
  const byDay = new Map<number, number>();
  let total = 0;
  for (const row of logs) {
    const ts = parseLogDate(row.timestamp);
    if (!ts || ts < from || ts >= to) continue;
    const c = entryCost(row);
    total += c;
    const day = ts.getDate();
    byDay.set(day, (byDay.get(day) || 0) + c);
  }
  const last = now.getMonth() === from.getMonth() ? now.getDate() : new Date(to.getTime() - 1).getDate();
  const points = [];
  for (let d = 1; d <= last; d++) points.push(byDay.get(d) || 0);
  return { total, points, from, to };
}
