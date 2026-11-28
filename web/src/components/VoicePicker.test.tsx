import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { useState } from 'react';

const previewVoice = vi.fn();
vi.mock('@/api/production', async () => {
  const actual = await vi.importActual<typeof import('@/api/production')>('@/api/production');
  return { ...actual, previewVoice: (...a: unknown[]) => previewVoice(...a) };
});

import VoicePicker, { EMPTY_DRAFT, type VoiceDraft } from './VoicePicker';

function Harness({ initial, projectId, characterId, hasReference }: { initial: VoiceDraft; projectId?: string; characterId?: string; hasReference?: boolean }) {
  const [d, setD] = useState(initial);
  return <VoicePicker draft={d} onChange={setD} testPrefix="t" projectId={projectId} characterId={characterId} hasReference={hasReference} onUpload={() => undefined} />;
}

describe('VoicePicker (blocker 1: listen before generating)', () => {
  beforeEach(() => {
    previewVoice.mockReset();
    previewVoice.mockResolvedValue({ url: 'http://x/api/v1/tts/preview/p-1?v=1' });
    vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(() => Promise.resolve());
  });

  it('ready-made voice: a list, then «Прослушать пробную фразу»', async () => {
    render(<Harness initial={{ ...EMPTY_DRAFT }} />);
    expect(screen.getByRole('radio', { name: /Готовый голос.*CustomVoice/ })).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByTestId('t-preview')).toBeDisabled();
    fireEvent.change(screen.getByTestId('t-speaker'), { target: { value: 'Vivian' } });
    fireEvent.click(screen.getByTestId('t-preview'));
    await waitFor(() => expect(previewVoice).toHaveBeenCalledWith(expect.objectContaining({ mode: 'custom_voice', speaker: 'Vivian' })));
    expect(await screen.findByTestId('t-preview-audio')).toHaveAttribute('src', 'http://x/api/v1/tts/preview/p-1?v=1');
  });

  it('description: listen needs a description; the example is a placeholder', async () => {
    render(<Harness initial={{ ...EMPTY_DRAFT }} />);
    fireEvent.click(screen.getByTestId('t-mode-voice_design'));
    expect(screen.getByTestId('t-desc')).toHaveAttribute('placeholder', expect.stringContaining('тёплый спокойный'));
    expect(screen.getByTestId('t-preview')).toBeDisabled();
    fireEvent.change(screen.getByTestId('t-desc'), { target: { value: 'низкий хриплый голос' } });
    fireEvent.click(screen.getByTestId('t-preview'));
    await waitFor(() => expect(previewVoice).toHaveBeenCalledWith(expect.objectContaining({ mode: 'voice_design', voice_description: 'низкий хриплый голос' })));
  });

  it('clone: upload + hint about the transcript; listen only once the reference is on the server', async () => {
    const { rerender } = render(<Harness initial={{ ...EMPTY_DRAFT, mode: 'clone' }} projectId="p" characterId="c" />);
    expect(screen.getByTestId('t-ref-pick')).toHaveTextContent('Загрузить запись');
    expect(screen.getByText(/те же слова, что звучат в записи/)).toBeInTheDocument();
    expect(screen.getByTestId('t-preview')).toBeDisabled();
    rerender(<Harness initial={{ ...EMPTY_DRAFT, mode: 'clone' }} projectId="p" characterId="c" hasReference />);
    fireEvent.click(screen.getByTestId('t-preview'));
    await waitFor(() => expect(previewVoice).toHaveBeenCalledWith(expect.objectContaining({ mode: 'clone', project_id: 'p', character_id: 'c' })));
  });

  it('shows the server reason when the preview is refused', async () => {
    previewVoice.mockRejectedValue(new Error('сначала загрузите образец голоса (3–15 с)'));
    render(<Harness initial={{ ...EMPTY_DRAFT, qwen_speaker: 'Ryan' }} />);
    fireEvent.click(screen.getByTestId('t-preview'));
    expect(await screen.findByTestId('t-preview-error')).toHaveTextContent('сначала загрузите образец');
  });
});
