import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import MarkupDiff from './MarkupDiff';

// pc-run-fixes #5: a sparse «Полная» answer must be visible, with a way to run «Дорасширение».
vi.mock('@/components/xai/XaiMarkupLauncher', () => ({
  default: (p: { label?: string; mode: string; lineIds: string[] }) => (
    <button type="button" data-testid="launcher" data-mode={p.mode} data-ids={p.lineIds.join(',')}>{p.label}</button>
  ),
}));

vi.mock('@/api/xai-flow', () => ({
  getRequest: vi.fn(async () => ({
    id: 'req-2',
    status: 'sent',
    mode: 'full',
    actual_cost: 0.0126,
    prompt_tokens: 2972,
    completion_tokens: 2588,
    result: {
      diff: [
        { line_id: 'L1', original: 'Отстань. Надоел.', proposed: '[раздражённо] Отстань. Надоел.', changed: true },
        { line_id: 'L2', original: 'И квасу мне принесешь.', proposed: 'И квасу мне принесешь.', changed: false },
      ],
      coverage: {
        lines: 18,
        counts: { stress: 0, yo: 0, emotion: 2, pause: 3 },
        pct: { stress: 0, yo: 0, emotion: 0.111, pause: 0.167 },
        sparse_line_ids: ['L1', 'L2'],
      },
      coverage_warning: 'Разметка неполная: ударения 0%, ё 0%, эмоции 11%, паузы 17% реплик. Ниже порога: ударения, эмоции.',
    },
  })),
  listLogs: vi.fn(),
  acceptRequest: vi.fn(),
  rejectRequest: vi.fn(),
}));

describe('MarkupDiff coverage', () => {
  it('shows coverage chips, the warning and an expand launcher for sparse lines', async () => {
    render(
      <MemoryRouter initialEntries={['/project/p1/diff?request=req-2']}>
        <Routes>
          <Route path="/project/:id/diff" element={<MarkupDiff />} />
        </Routes>
      </MemoryRouter>,
    );
    expect(await screen.findByTestId('diff-coverage-warning')).toHaveTextContent('Разметка неполная');
    expect(screen.getByTestId('coverage-stress')).toHaveTextContent('ударения 0%');
    expect(screen.getByTestId('coverage-emotion')).toHaveTextContent('эмоции 11%');
    const launcher = screen.getByTestId('launcher');
    expect(launcher).toHaveAttribute('data-mode', 'expand');
    expect(launcher).toHaveAttribute('data-ids', 'L1,L2');
    expect(launcher).toHaveTextContent('Дорасширить слабые строки (2)');
  });
});
