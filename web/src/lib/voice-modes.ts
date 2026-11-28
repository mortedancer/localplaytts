/**
 * pc-run-fixes-6: one set of voice-mode names everywhere (wizard, voice setup, profile, editor):
 * plain Russian first, the engine's technical name as a small caption.
 */
import type { Character, VoiceMode } from '@/types/models';

export interface VoiceModeInfo {
  id: VoiceMode;
  title: string;
  tech: string;
  hint: string;
}

export const VOICE_MODE_LIST: VoiceModeInfo[] = [
  { id: 'custom_voice', title: 'Готовый голос', tech: 'CustomVoice', hint: 'Выберите голос из набора и сразу послушайте.' },
  { id: 'clone', title: 'Голос по образцу', tech: 'Base clone', hint: 'Загрузите свою запись 3–15 секунд — программа повторит этот голос.' },
  { id: 'voice_design', title: 'Голос по описанию', tech: 'VoiceDesign', hint: 'Опишите голос словами, например: «тёплый спокойный женский голос, говорит неспешно».' },
];

/** Not a picker mode: set by «Назначить» on a Fish voice in the voices library. */
export const FISH_MODE_INFO: VoiceModeInfo = {
  id: 'fish_design', title: 'Голос Fish', tech: 'Drama 3 · Runpod',
  hint: 'Готовый голос Fish Audio Drama 3: описание + seed, озвучивается через Runpod. Сменить — в библиотеке голосов или выберите вариант выше.',
};

export const DESIGN_EXAMPLE = 'тёплый спокойный женский голос, говорит неспешно и разборчиво';
export const REF_TEXT_HINT = 'Напишите те же слова, что звучат в записи, — так голос получится точнее.';

export function normMode(mode: string | null | undefined): VoiceMode {
  const m = String(mode || '').toLowerCase();
  if (m === 'clone' || m === 'base' || m === 'base_clone') return 'clone';
  if (m === 'voice_design' || m === 'design' || m === 'voicedesign') return 'voice_design';
  if (m === 'fish_design' || m === 'fish') return 'fish_design';
  return 'custom_voice';
}

export function modeInfo(mode: string | null | undefined): VoiceModeInfo {
  const id = normMode(mode);
  return id === 'fish_design' ? FISH_MODE_INFO : VOICE_MODE_LIST.find((m) => m.id === id)!;
}

/** Ready-made voices (same nine names as the voices library). */
export const PRESET_SPEAKERS: Array<{ id: string; name: string; gender: 'male' | 'female'; tags: string }> = [
  { id: 'Ryan', name: 'Ryan', gender: 'male', tags: 'мужской, спокойный' },
  { id: 'Aiden', name: 'Aiden', gender: 'male', tags: 'мужской, тёплый' },
  { id: 'Vivian', name: 'Vivian', gender: 'female', tags: 'женский, спокойный' },
  { id: 'Serena', name: 'Serena', gender: 'female', tags: 'женский, тёплый' },
  { id: 'Dylan', name: 'Dylan', gender: 'male', tags: 'мужской, драматичный' },
  { id: 'Eric', name: 'Eric', gender: 'male', tags: 'мужской, спокойный' },
  { id: 'Uncle_Fu', name: 'Uncle Fu', gender: 'male', tags: 'мужской, тёплый' },
  { id: 'Ono_Anna', name: 'Ono Anna', gender: 'female', tags: 'женский, спокойный' },
  { id: 'Sohee', name: 'Sohee', gender: 'female', tags: 'женский, спокойный' },
];

export function presetLabel(id: string): string {
  const p = PRESET_SPEAKERS.find((s) => s.id === id);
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
  if (mode === 'custom_voice') return String(v.qwen_speaker || '').trim() ? null : 'не выбран готовый голос';
  if (mode === 'voice_design') return String(v.voice_description || '').trim() ? null : 'нет описания голоса';
  if (mode === 'fish_design') return String(v.voice_description || '').trim() ? null : 'у Fish-голоса нет описания';
  return v.reference_audio_path || v.reference_audio ? null : 'нет образца для клона';
}

/** Short summary for lists: «Готовый голос · Vivian», «Голос по образцу · образец загружен». */
export function voiceSummary(vp: VP | null | undefined): string {
  const v = (vp || {}) as Record<string, unknown>;
  const info = modeInfo(v.mode as string);
  const problem = voiceProblem(vp);
  if (problem) return `${info.title} · ${problem}`;
  if (info.id === 'custom_voice') return `${info.title} · ${PRESET_SPEAKERS.find((s) => s.id === v.qwen_speaker)?.name ?? String(v.qwen_speaker)}`;
  if (info.id === 'clone') return `${info.title} · образец загружен`;
  if (info.id === 'fish_design') return `${info.title} · ${String(v.voice_name || v.fish_voice_id || 'по описанию')}`;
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
  return `${n} ${pluralRu(n, ['строка', 'строки', 'строк'])}`;
}

/** Line statuses in Russian (the profile showed «draft»). */
export const LINE_STATUS_RU: Record<string, string> = {
  draft: 'черновик',
  marked: 'размечено',
  stale: 'устарело',
  queued: 'в очереди',
  generating: 'озвучивается',
  ready: 'готово',
  error: 'ошибка',
  skipped: 'пропуск',
};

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
  return g?.reason || (typeof p.tts_error === 'string' ? p.tts_error : '') || 'проверка забраковала все попытки';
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
