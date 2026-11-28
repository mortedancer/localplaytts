import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import XaiConfirmDialog, { scopeCountLine, scopeSummary } from './XaiConfirmDialog';
import { estimateRequest } from '@/lib/xai-cost';
import type { XaiSettings } from '@/types/models';

const settings: XaiSettings = {
  key_configured: true,
  key_preview: '••••••••••••••••',
  module_enabled: true,
  daily_budget_usd: 5,
  project_budget_usd: 5,
  confirm_threshold_tokens: 8000,
  confirm_threshold_usd: 0.05,
  system_prompt_style: 'balanced',
  skip_confirm_below_tokens: 0,
};

describe('XaiConfirmDialog', () => {
  it('renders the leave-machine warning, estimate and confirm button, but never the API key', () => {
    const estimate = estimateRequest({
      chars: 12_450,
      mode: 'full',
      project_spent_usd: 0.42,
      project_budget_usd: 5,
      session_spent_usd: 0.07,
    });
    const onClose = vi.fn();
    const onConfirm = vi.fn();
    render(
      <XaiConfirmDialog open estimate={estimate} settings={settings} onClose={onClose} onConfirm={onConfirm} />,
    );

    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByText(/The text will be sent to xAI servers/)).toBeInTheDocument();
    expect(screen.getByText('Confirm the xAI request')).toBeInTheDocument();
    expect(screen.getByText('Full markup')).toBeInTheDocument();
    expect(screen.getByTestId('xai-confirm-submit')).toHaveTextContent('Confirm and send');
    expect(screen.getByText(/Spent on the project/)).toBeInTheDocument();
    expect(screen.getByText(/Spent this session/)).toBeInTheDocument();

    const html = document.body.textContent ?? '';
    expect(html).not.toMatch(/xai-[a-z0-9-]+/i);
    expect(html).not.toContain('super-secret');
  });

  it('does not render when closed', () => {
    const estimate = estimateRequest({ chars: 100, mode: 'format-only' });
    render(
      <XaiConfirmDialog
        open={false}
        estimate={estimate}
        settings={settings}
        onClose={() => undefined}
        onConfirm={() => undefined}
      />,
    );
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});

describe('xai_markup_scope: confirm dialog counts', () => {
  it('shows the exact line count, scene title, and does not call a multi-part job a «scene»', () => {
    const estimate = {
      ...estimateRequest({ chars: 12_450, mode: 'full', project_spent_usd: 0.42, project_budget_usd: 5, session_spent_usd: 0.07 }),
      scope: 'scene' as const,
      line_count: 119,
      scene_count: 1,
      scene_titles: ['Scene 1 ПУДРА'],
      breakdown: { dialogue: 90, stage_direction: 28, heading: 1 },
      chunks: 2,
    };
    render(
      <XaiConfirmDialog open estimate={estimate} settings={settings} onClose={() => undefined} onConfirm={() => undefined} />,
    );
    expect(screen.getByTestId('xai-confirm-scope-text')).toHaveTextContent(/Scene 1|Сцена 1|ПУДРА/);
    expect(screen.getByTestId('xai-confirm-line-count').textContent).toMatch(/119 lines/);
    expect(screen.getByTestId('xai-confirm-line-count').textContent).toMatch(/dialogue 90/);
    expect(screen.queryByTestId('xai-confirm-project-warn')).toBeNull();
    expect(screen.getByText(/The text is split into/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/Scene длинная/);
  });

  it('warns that the whole project will be sent, with exact counts', () => {
    const estimate = {
      ...estimateRequest({ chars: 50_000, mode: 'full', project_spent_usd: 0, project_budget_usd: 5, session_spent_usd: 0 }),
      scope: 'project' as const,
      line_count: 950,
      scene_count: 8,
      scene_titles: ['До утра'],
      breakdown: { dialogue: 746, stage_direction: 203, heading: 1 },
      chunks: 12,
    };
    render(
      <XaiConfirmDialog open estimate={estimate} settings={settings} onClose={() => undefined} onConfirm={() => undefined} />,
    );
    expect(screen.getByTestId('xai-confirm-scope-text').textContent).toMatch(/The whole project/);
    expect(screen.getByTestId('xai-confirm-line-count').textContent).toMatch(/950 lines/);
    expect(screen.getByTestId('xai-confirm-project-warn').textContent).toBe(
      'All of these will be sent 950 lines in all 8 scenes',
    );
  });

  it('scopeSummary / scopeCountLine use Russian plurals', () => {
    expect(scopeSummary({ scope: 'selection', line_count: 3 } as never)).toBe('Selection, 3 lines');
    expect(scopeSummary({ scope: 'selection', line_count: 1 } as never)).toBe('Selection, 1 line');
    expect(scopeCountLine({ scope: 'project', line_count: 5, scene_count: 2 } as never)).toMatch(/5 lines, 2 scenes/);
  });
});
