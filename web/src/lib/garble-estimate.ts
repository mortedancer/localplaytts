import { t as tu } from '@/i18n';
/**
 * pc-run-fixes-5 #3: what the garble detector's ASR tier costs in time.
 * Measured on the PC (pc_run_2711c §10/§11.5): faster-whisper medium int8 on CPU,
 * 12.55–12.65 s per line on «Until Morning» scene 1 (71 lines, clips ~2.9 s) ⇒ +~15 min per scene.
 */
export const ASR_CPU_SEC_PER_LINE = 12.5;

export function formatMinutes(sec: number): string {
  if (sec < 90) return tu('t.2dd8ed31ee', { p0: Math.round(sec) });
  const min = Math.round(sec / 60);
  if (min < 60) return tu('t.f3b7422bb3', { p0: min });
  const h = Math.floor(min / 60);
  const m = min % 60;
  return m ? tu('t.d24d7119e0', { p0: h, p1: m }) : tu('t.93c2902098', { p0: h });
}

export function garbleAsrEstimate(lines: number, device = 'cpu'): string {
  if (device === 'cuda') {
    return tu('s.3c6249f1c7');
  }
  const n = Math.max(0, Math.round(lines));
  return tu('t.e32ce17805', { p0: ASR_CPU_SEC_PER_LINE, p1: n, p2: formatMinutes(n * ASR_CPU_SEC_PER_LINE) });
}
