import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import MarkupDiff from './MarkupDiff';

vi.mock('@/api/xai-flow', () => ({
  getRequest: vi.fn(async () => ({
    id: 'req-3',
    status: 'sent',
    mode: 'full',
    actual_cost: 0.05,
    prompt_tokens: 13939,
    completion_tokens: 2588,
    total_tokens: 17207,
    result: { diff: [{ line_id: 'L1', original: 'Кира.', proposed: 'Ки́ра.', changed: true }] },
  })),
  listLogs: vi.fn(),
  acceptRequest: vi.fn(),
  rejectRequest: vi.fn(),
}));

describe('MarkupDiff token label (pc-run-fixes-2 #6)', () => {
  it('shows the billed total including reasoning tokens', async () => {
    render(
      <MemoryRouter initialEntries={['/project/p1/diff?request=req-3']}>
        <Routes>
          <Route path="/project/:id/diff" element={<MarkupDiff />} />
        </Routes>
      </MemoryRouter>,
    );
    const label = await screen.findByTestId('diff-tokens');
    await vi.waitFor(() => expect(label.textContent?.replace(/\s/g, '')).toMatch(/17[,.]?207/));
    expect(label.textContent).toContain('incl. reasoning');
    expect(label.getAttribute('title')).toMatch(/reasoning 680/);
  });
});
