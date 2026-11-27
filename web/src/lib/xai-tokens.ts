/**
 * pc-run-fixes-2 #6: tokens of a request INCLUDING reasoning. xAI reports
 * total_tokens = prompt + completion + reasoning (reasoning separate from completion),
 * so prompt+completion under-counted (16 527 shown vs 17 207 billed on the PC).
 */
export function logTokenTotals(log: {
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  total_tokens?: number | null;
} | null | undefined): { total: number; prompt: number; completion: number; reasoning: number } {
  const prompt = Number(log?.prompt_tokens ?? 0) || 0;
  const completion = Number(log?.completion_tokens ?? 0) || 0;
  const reported = Number(log?.total_tokens ?? 0) || 0;
  const total = Math.max(reported, prompt + completion);
  return { total, prompt, completion, reasoning: Math.max(0, total - prompt - completion) };
}
