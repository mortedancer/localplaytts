/**
 * pc-run-fixes-5 #3: what the garble detector's ASR tier costs in time.
 * Measured on the PC (pc_run_2711c §10/§11.5): faster-whisper medium int8 on CPU,
 * 12.55–12.65 s per line on «До утра» сцена 1 (71 lines, clips ~2.9 s) ⇒ +~15 min per scene.
 */
export const ASR_CPU_SEC_PER_LINE = 12.5;

export function formatMinutes(sec: number): string {
  if (sec < 90) return `${Math.round(sec)} с`;
  const min = Math.round(sec / 60);
  if (min < 60) return `${min} мин`;
  const h = Math.floor(min / 60);
  const m = min % 60;
  return m ? `${h} ч ${m} мин` : `${h} ч`;
}

export function garbleAsrEstimate(lines: number, device = 'cpu'): string {
  if (device === 'cuda') {
    return 'на GPU (cuda) заметно быстрее, но не замерено; на CPU ≈12.5 с на реплику';
  }
  const n = Math.max(0, Math.round(lines));
  return `≈${ASR_CPU_SEC_PER_LINE} с на реплику на CPU (medium) — на ${n} реплик +≈${formatMinutes(n * ASR_CPU_SEC_PER_LINE)} к синтезу`;
}
