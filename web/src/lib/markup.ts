import { t as tu } from '@/i18n';
/** Tokenizer and highlighter for play markup (ТЗ §2.4). */

export type MarkupKind =
  | 'text'
  | 'character'
  | 'emotion'
  | 'stress'
  | 'break'
  | 'pause_tag'
  | 'instruct'
  | 'rate'
  | 'emphasis'
  | 'whisper'
  | 'note'
  | 'ellipsis';

export interface MarkupToken {
  kind: MarkupKind;
  value: string;
  raw: string;
  start: number;
  end: number;
}

const WHISPER_BRACKET = /^\[(?:шёпотом|шепотом|шёпот|whisper)\]$/i;

interface Rule {
  kind: MarkupKind;
  recategorize?: (raw: string) => MarkupKind;
  re: RegExp;
}

const RULES: Rule[] = [
  { kind: 'note', re: /\/\/[^\n]*/g },
  { kind: 'instruct', re: /\binstruct:\s+[^<\n]+/gi },
  { kind: 'break', re: /<\s*break\s*(?::\s*[\d.]+\s*(?:ms|s))?\s*\/?\s*>|<\s*\/\s*break\s*>/gi },
  { kind: 'rate', re: /<\s*rate\s*(?::\s*[\d.]+)?\s*\/?\s*>|<\s*\/\s*rate\s*>/gi },
  { kind: 'emphasis', re: /<\s*\/?\s*emphasis\s*>|<\s*\/?\s*эмфаза\s*>/gi },
  { kind: 'whisper', re: /<\s*\/?\s*whisper\s*>|<\s*\/?\s*шёпот(?:ом)?\s*>/gi },
  { kind: 'pause_tag', re: /(?:<\s*\/\s*>\s*)?\[\s*пауза\s*:\s*[\d.]+\s*(?:s|мс|ms)?\s*\]/gi },
  {
    kind: 'emotion',
    recategorize: (raw) => (WHISPER_BRACKET.test(raw.trim()) ? 'whisper' : 'emotion'),
    re: /\[[^\]]+\]/g,
  },
  { kind: 'character', re: /(^|[\n])([A-ZА-ЯЁ][A-Za-zА-Яа-яЁё\-]{0,40}(?:\s+[A-ZА-ЯЁ][A-Za-zА-Яа-яЁё\-]{0,40}){0,3}):/g },
  { kind: 'ellipsis', re: /\.{3}|…/g },
  { kind: 'stress', re: /[A-Za-zА-Яа-яЁё]*\+[аеёиоуыэюяaeiouyАЕЁИОУЫЭЮЯAEIOUY][A-Za-zА-Яа-яЁё]*/g },
  {
    kind: 'stress',
    re: /[A-Za-zА-Яа-яЁё]*[АаЕеЁёИиОоУуЫыЭэЮюЯяAaEeIiOoUuYy][\u0301\u0341][A-Za-zА-Яа-яЁё]*/g,
  },
];

function resetRegexes(): void {
  for (const rule of RULES) rule.re.lastIndex = 0;
}

/**
 * Tokenize a marked line into highlighted spans.
 * Earlier-starting matches win; if two start at the same index the longer one wins.
 */
export function tokenizeMarkup(input: string): MarkupToken[] {
  if (!input) return [];
  resetRegexes();

  type Hit = { start: number; end: number; kind: MarkupKind; raw: string };
  const hits: Hit[] = [];

  for (const rule of RULES) {
    rule.re.lastIndex = 0;
    let m: RegExpExecArray | null;
    while ((m = rule.re.exec(input)) !== null) {
      let start = m.index;
      let raw = m[0];
      // Character rule includes a leading newline in group 1 — keep the newline as text.
      if (rule.kind === 'character' && m[1]) {
        start += m[1].length;
        raw = raw.slice(m[1].length);
      }
      const end = start + raw.length;
      if (end <= start) {
        if (rule.re.lastIndex === m.index) rule.re.lastIndex += 1;
        continue;
      }
      const kind = rule.recategorize ? rule.recategorize(raw) : rule.kind;
      hits.push({ start, end, kind, raw });
      if (rule.re.lastIndex === m.index) rule.re.lastIndex += 1;
    }
  }

  hits.sort((a, b) => a.start - b.start || b.end - a.end);

  const chosen: Hit[] = [];
  let cursor = 0;
  for (const hit of hits) {
    if (hit.start < cursor) continue;
    chosen.push(hit);
    cursor = hit.end;
  }

  const tokens: MarkupToken[] = [];
  let i = 0;
  for (const hit of chosen) {
    if (hit.start > i) {
      const raw = input.slice(i, hit.start);
      tokens.push({ kind: 'text', value: raw, raw, start: i, end: hit.start });
    }
    tokens.push({
      kind: hit.kind,
      value: hit.raw,
      raw: hit.raw,
      start: hit.start,
      end: hit.end,
    });
    i = hit.end;
  }
  if (i < input.length) {
    const raw = input.slice(i);
    tokens.push({ kind: 'text', value: raw, raw, start: i, end: input.length });
  }
  return tokens;
}

export function tokenClassName(kind: MarkupKind): string {
  return `mk mk-${kind}`;
}

export const MARKUP_KIND_LABEL: Record<MarkupKind, string> = {
  text: tu('s.4b9709cf0d'),
  character: tu('s.656799158d'),
  emotion: tu('s.ed7fad5a6c'),
  stress: tu('s.953b7986b7'),
  break: tu('s.9627af1c25'),
  pause_tag: tu('s.9627af1c25'),
  instruct: 'instruct',
  rate: tu('s.af85d77f04'),
  emphasis: tu('s.c22aef0e95'),
  whisper: tu('s.302ac2cd43'),
  note: tu('s.6018f95509'),
  ellipsis: tu('s.8c0ec10c89'),
};


export type WordDiffKind = 'same' | 'add' | 'del';
export interface WordDiffToken {
  raw: string;
  kind: WordDiffKind;
}

/** Word-level LCS diff for the markup Diff table (insertions / deletions). */
export function wordDiff(original: string, proposed: string): { left: WordDiffToken[]; right: WordDiffToken[] } {
  const split = (s: string) => (s || '').split(/(\s+)/).filter((p) => p.length > 0);
  const a = split(original || '');
  const b = split(proposed || '');
  const n = a.length;
  const m = b.length;
  const dp: number[][] = Array.from({ length: n + 1 }, () => Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const left: WordDiffToken[] = [];
  const right: WordDiffToken[] = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) {
      left.push({ raw: a[i], kind: 'same' });
      right.push({ raw: b[j], kind: 'same' });
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      left.push({ raw: a[i], kind: 'del' });
      i++;
    } else {
      right.push({ raw: b[j], kind: 'add' });
      j++;
    }
  }
  while (i < n) {
    left.push({ raw: a[i], kind: 'del' });
    i++;
  }
  while (j < m) {
    right.push({ raw: b[j], kind: 'add' });
    j++;
  }
  return { left, right };
}
