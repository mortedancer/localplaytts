/**
 * pc-run-fixes-6: one set of voice-mode names everywhere (wizard, voice setup, profile, editor):
 * plain Russian first, the engine's technical name as a small caption.
 */
import type { Character, VoiceMode } from '@/types/models';
import { getLocale, t as tu } from '@/i18n';

export interface VoiceModeInfo {
  id: VoiceMode;
  title: string;
  tech: string;
  hint: string;
}

export function voiceModeList(): VoiceModeInfo[] {
  return [
    { id: 'custom_voice', title: tu('s.d732850a40'), tech: 'CustomVoice', hint: tu('s.d71f9c18ec') },
    { id: 'clone', title: tu('s.9fe180ca89'), tech: 'Base clone', hint: tu('s.810c0a86d5') },
    { id: 'voice_design', title: tu('s.1c66658417'), tech: 'VoiceDesign', hint: tu('s.ddaca4bfb5') },
  ];
}

/** Not a picker mode: set by «Назначить» on a Fish voice in the voices library. */
export function fishModeInfo(): VoiceModeInfo {
  return {
    id: 'fish_design', title: tu('s.ba712c902e'), tech: 'Drama 3 · Runpod',
    hint: tu('s.9202ad32eb'),
  };
}

/** Example voice description — model input, stays Russian. */
export const DESIGN_EXAMPLE = 'тёплый спокойный женский голос, говорит неспешно и разборчиво';
export function refTextHint(): string {
  return tu('s.1999c3d924');
}

export function normMode(mode: string | null | undefined): VoiceMode {
  const m = String(mode || '').toLowerCase();
  if (m === 'clone' || m === 'base' || m === 'base_clone') return 'clone';
  if (m === 'voice_design' || m === 'design' || m === 'voicedesign') return 'voice_design';
  if (m === 'fish_design' || m === 'fish') return 'fish_design';
  return 'custom_voice';
}

export function modeInfo(mode: string | null | undefined): VoiceModeInfo {
  const id = normMode(mode);
  return id === 'fish_design' ? fishModeInfo() : voiceModeList().find((m) => m.id === id)!;
}

/** Ready-made voices (same nine names as the voices library). */
export function presetSpeakers(): Array<{ id: string; name: string; gender: 'male' | 'female'; tags: string }> {
  return [
  { id: 'Ryan', name: 'Ryan', gender: 'male', tags: tu('s.a1a09d2e0e') },
  { id: 'Aiden', name: 'Aiden', gender: 'male', tags: tu('s.b376b51727') },
  { id: 'Vivian', name: 'Vivian', gender: 'female', tags: tu('s.ef8aa04931') },
  { id: 'Serena', name: 'Serena', gender: 'female', tags: tu('s.d0c8d2ede4') },
  { id: 'Dylan', name: 'Dylan', gender: 'male', tags: tu('s.59d20bd53b') },
  { id: 'Eric', name: 'Eric', gender: 'male', tags: tu('s.a1a09d2e0e') },
  { id: 'Uncle_Fu', name: 'Uncle Fu', gender: 'male', tags: tu('s.b376b51727') },
  { id: 'Ono_Anna', name: 'Ono Anna', gender: 'female', tags: tu('s.ef8aa04931') },
  { id: 'Sohee', name: 'Sohee', gender: 'female', tags: tu('s.ef8aa04931') },
];
}

export function presetLabel(id: string): string {
  const p = presetSpeakers().find((s) => s.id === id);
  return p ? `${p.name} — ${p.tags}` : id;
}

/** A different ready-made voice per character, as a suggestion (it can be changed and listened to). */
export function suggestSpeaker(index: number): string {
  const order = ['Vivian', 'Ryan', 'Serena', 'Aiden', 'Ono_Anna', 'Dylan', 'Sohee', 'Eric', 'Uncle_Fu'];
  return order[index % order.length];
}

type VP = Partial<Character['voice_profile']> & Record<string, unknown>;

/** null = the voice is usable; otherwise why not (mirrors the API's voicecheck.py). */
export function voiceProblem(vp: VP | null | undefined): string | null {
  const v = (vp || {}) as Record<string, unknown>;
  const mode = normMode(v.mode as string);
  if (mode === 'custom_voice') return String(v.qwen_speaker || '').trim() ? null : tu('s.9142d4129c');
  if (mode === 'voice_design') return String(v.voice_description || '').trim() ? null : tu('s.e4f53571ee');
  if (mode === 'fish_design') return String(v.voice_description || '').trim() ? null : tu('s.a10414e75e');
  return v.reference_audio_path || v.reference_audio ? null : tu('s.1b6e9df167');
}

/** Short summary for lists: «Готовый голос · Vivian», «Голос по образцу · образец загружен». */
export function voiceSummary(vp: VP | null | undefined): string {
  const v = (vp || {}) as Record<string, unknown>;
  const info = modeInfo(v.mode as string);
  const problem = voiceProblem(vp);
  if (problem) return `${info.title} · ${problem}`;
  if (info.id === 'custom_voice') return `${info.title} · ${presetSpeakers().find((s) => s.id === v.qwen_speaker)?.name ?? String(v.qwen_speaker)}`;
  if (info.id === 'clone') return tu('t.86afe0fdd1', { p0: info.title });
  if (info.id === 'fish_design') return tu('t.9482534b8f', { p0: info.title, p1: String(v.voice_name || v.fish_voice_id || tu('s.4cab979593')) });
  const d = String(v.voice_description || '');
  return `${info.title} · «${d.length > 28 ? d.slice(0, 27) + '…' : d}»`;
}

/** 1 строка, 2 строки, 5 строк (and any other noun forms). */
export function pluralRu(n: number, forms: [string, string, string]): string {
  const a = Math.abs(n) % 100;
  const b = a % 10;
  if (a > 10 && a < 20) return forms[2];
  if (b > 1 && b < 5) return forms[1];
  if (b === 1) return forms[0];
  return forms[2];
}

export function linesWord(n: number): string {
  const one = tu('s.0a2652e476');
  const few = tu('s.a63e23d347');
  const many = tu('s.730f20f161');
  const word = getLocale() === 'ru' ? pluralRu(n, [one, few, many]) : (n === 1 ? one : few);
  return tu('t.99ecfde5ee', { p0: n, p1: word });
}

/** Line statuses in Russian (the profile showed «draft»). */
export function lineStatusLabels(): Record<string, string> {
  return {
    draft: tu('s.db4d819570'),
    marked: tu('s.2470f18c8b'),
    stale: tu('s.805d8f26ec'),
    queued: tu('s.81e54bd8de'),
    generating: tu('s.8a8dd73f84'),
    ready: tu('s.15465696c6'),
    error: tu('s.c394f7f85f'),
    skipped: tu('s.b602c57d22'),
  };
}

/** «Подозрение на брак»: the quality check rejected every attempt (status error + tts_check),
 * or «Перепроверить» found the voiced take bad (params.garble_suspect, audio kept). */
export function isGarbleSuspect(line: { status: string; params?: object | null }): boolean {
  const p = (line.params || {}) as Record<string, unknown>;
  if (p.garble_suspect) return true;
  return line.status === 'error' && Array.isArray(p.tts_check) && (p.tts_check as unknown[]).length > 0;
}

export function garbleReason(line: { params?: object | null }): string {
  const p = (line.params || {}) as Record<string, unknown>;
  const g = p.garble_suspect as { reason?: string } | undefined;
  return g?.reason || (typeof p.tts_error === 'string' ? p.tts_error : '') || tu('s.cc4466d045');
}

/** Same comparison phrase as the API's PREVIEW_PHRASE. */
export const PREVIEW_PHRASE_RU = 'Здравствуйте. Так звучит мой голос: спокойно, ясно и чуть-чуть взволнованно.';

/** Yuzi #6: one set of default generation params for every form (library clone panel, profile). */
export const VOICE_DEFAULTS = { temperature: 0.75, top_p: 0.9, seed: 12345 } as const;

/** pc7: the line was voiced before its character got the current editor voice (version) —
 *  the take is kept, only marked «сделано старой версией голоса». */
export function isOldVoiceTake(
  line: { audio_path?: string | null; params?: object | null },
  character: { voice_profile?: object | null } | null | undefined,
): boolean {
  const ref = (character?.voice_profile as { voice_ref?: string } | null | undefined)?.voice_ref;
  if (!ref || !line.audio_path) return false;
  return ((line.params || {}) as { voice_ref?: string }).voice_ref !== ref;
}
