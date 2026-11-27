import { describe, expect, it } from 'vitest';
import { defaultPathHint, displayWinPath } from './win-path';

describe('displayWinPath', () => {
  it('leaves a correctly escaped Windows path alone', () => {
    expect(displayWinPath(String.raw`D:\models\Qwen3-TTS`)).toBe(String.raw`D:\models\Qwen3-TTS`);
  });

  it('collapses JSON-escaped backslashes', () => {
    // A string that actually contains doubled backslashes (as if JSON was shown raw).
    const doubled = 'D:\\\\models\\\\Qwen3-TTS';
    expect(displayWinPath(doubled)).toBe(String.raw`D:\models\Qwen3-TTS`);
  });

  it('builds the «По умолчанию» hint with single backslashes', () => {
    const hint = defaultPathHint(String.raw`D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-CustomVoice`);
    expect(hint).toBe(String.raw`По умолчанию D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-CustomVoice`);
    expect(hint.includes('\\\\')).toBe(false);
  });
});
