import type { LineTake } from '@/types/models';

/** pc7 D6: what a take is — engine / voice / generation tempo / where it came from. */
const ENGINE: Record<string, string> = { runpod_fish: 'Fish', fish: 'Fish', qwen: 'Qwen', xai: 'xAI', mock: 'тест' };
const FISH_MODES = new Set(['fish_design', 'clone_fish']);

export function takeEngine(t: LineTake): string {
  if (t.engine) return ENGINE[t.engine] || t.engine;
  if (t.mode && (FISH_MODES.has(t.mode) || t.mode.startsWith('fish'))) return 'Fish';
  if (t.mode) return 'Qwen';
  return '';
}

export function takeTempo(t: LineTake): string {
  const r = Number(t.rate);
  if (!t.rate || !Number.isFinite(r)) return '';
  return `×${Number(r.toFixed(2))}`;
}

const SOURCE: Record<string, string> = { cache: 'из кэша', previous: 'прежний', import: 'импорт', recovered: 'восстановлен после рестарта' };

export function takeFacts(t: LineTake): string[] {
  const out: string[] = [];
  const e = takeEngine(t);
  if (e) out.push(e);
  if (t.voice_name) out.push(t.voice_name + (t.voice_ref && /@v\d+$/.test(t.voice_ref) ? ` ${t.voice_ref.replace(/^.*@/, '')}` : ''));
  else if (t.speaker) out.push(t.speaker);
  const tempo = takeTempo(t);
  if (tempo) out.push(tempo);
  if (t.source && SOURCE[t.source]) out.push(SOURCE[t.source]);
  if (t.seed != null) out.push(`seed ${t.seed}`);
  // pc-run-fixes-10 B1: a paid take rejected by the check is kept and can still be chosen
  if (t.status === 'rejected') out.push(`брак по проверке${t.reason ? `: ${t.reason}` : ''}${t.asr_similarity != null ? ` (ASR ${Math.round(Number(t.asr_similarity) * 100)}%)` : ''}`);
  if (t.piece) out.push(`кусок ${t.piece}`);
  if (t.paid && t.usd != null) out.push(`оплачен $${Number(t.usd).toFixed(4)}`);
  return out;
}
