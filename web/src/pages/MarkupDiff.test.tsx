import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import MarkupDiff from './MarkupDiff';

vi.mock('@/api/xai-flow', () => ({
  getRequest: vi.fn(async () => ({
    id: 'req-1',
    status: 'sent',
    mode: 'expand',
    actual_cost: 0.012,
    prompt_tokens: 100,
    completion_tokens: 40,
    result: {
      diff: [
        {
          line_id: 'L1',
          original: 'Я устала от дороги.',
          proposed: '[устало] Я уста́ла от дороги.',
          changed: true,
        },
      ],
    },
  })),
  listLogs: vi.fn(),
  acceptRequest: vi.fn(),
  rejectRequest: vi.fn(),
}));

describe('MarkupDiff', () => {
  it('renders markup tags from the request diff', async () => {
    render(
      <MemoryRouter initialEntries={['/project/p1/diff?request=req-1']}>
        <Routes>
          <Route path="/project/:id/diff" element={<MarkupDiff />} />
        </Routes>
      </MemoryRouter>,
    );
    expect(await screen.findByText('[устало]')).toBeInTheDocument();
    const tag = screen.getByText('[устало]');
    expect(tag.className).toMatch(/mk-emotion/);
    expect(screen.getByText(/Actual:/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Accept all/ })).toBeInTheDocument();
  });
});
