import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import XaiConfirmDialog from './XaiConfirmDialog';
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
    expect(screen.getByText(/Текст будет отправлен на серверы xAI/)).toBeInTheDocument();
    expect(screen.getByText('Подтверждение запроса к xAI')).toBeInTheDocument();
    expect(screen.getByText('Полная разметка')).toBeInTheDocument();
    expect(screen.getByTestId('xai-confirm-submit')).toHaveTextContent('Подтвердить и отправить');
    expect(screen.getByText(/Потрачено в проекте/)).toBeInTheDocument();
    expect(screen.getByText(/Потрачено в сессии/)).toBeInTheDocument();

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
