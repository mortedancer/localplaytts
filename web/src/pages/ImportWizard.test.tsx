import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ImportWizard from './ImportWizard';
import { AppStateProvider } from '@/store/AppState';
import type { XaiSettings, SystemStatus } from '@/types/models';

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

const status: SystemStatus = {
  offline: false,
  gpu_name: 'no data',
  vram_used_gb: 0,
  vram_total_gb: 0,
  temperature_c: null,
  engine_version: '',
  engine_status: 'no data',
  workers_active: 0,
  disk_free_gb: 0,
  disk_total_gb: 0,
};

const parsePreview = vi.fn();
const estimatePreview = vi.fn();

vi.mock('@/api/client', () => ({
  api: {
    getXaiSettings: () => Promise.resolve(settings),
    updateXaiSettings: (p: Partial<XaiSettings>) => Promise.resolve({ ...settings, ...p }),
    getSystemStatus: () => Promise.resolve(status),
    getXaiSession: () => Promise.resolve({ session_spent_usd: 0, period: 'day', since: '', count: 0 }),
    createProject: vi.fn(),
  },
}));

vi.mock('@/api/xai-flow', async () => {
  const actual = await vi.importActual<typeof import('@/api/xai-flow')>('@/api/xai-flow');
  return {
    ...actual,
    parsePreview: (...args: unknown[]) => parsePreview(...args),
    estimatePreview: (...args: unknown[]) => estimatePreview(...args),
  };
});

function renderWizard() {
  return render(
    <MemoryRouter>
      <AppStateProvider>
        <ImportWizard />
      </AppStateProvider>
    </MemoryRouter>,
  );
}

describe('ImportWizard', () => {
  beforeEach(() => {
    parsePreview.mockReset();
    estimatePreview.mockReset();
    estimatePreview.mockRejectedValue(new Error('offline'));
    parsePreview.mockResolvedValue({
      acts: [],
      scenes: [{ id: 's1', title: 'Scene 1' }],
      characters: [
        { id: 'c1', name: 'Лопахин' },
        { id: 'c2', name: 'Дуняша' },
        { id: 'c3', name: 'Аня' },
        { id: 'c4', name: 'Раневская' },
      ],
      lines: [{ id: 'l1' }, { id: 'l2' }],
      warnings: [],
      committed: false,
    });
  });

  it('starts on step 1 and blocks Next without a name', async () => {
    renderWizard();
    expect(screen.getByRole('heading', { name: /New project/ })).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('import-next'));
    expect(await screen.findByRole('alert')).toHaveTextContent(/title|name/i);
  });

  it('walks through four steps and previews four characters after a file is chosen', async () => {
    renderWizard();
    fireEvent.change(screen.getByTestId('import-name'), { target: { value: 'Вишнёвый сад' } });
    fireEvent.click(screen.getByTestId('import-next'));
    const file = new File(
      ['АКТ I\nScene 1\nЛопахин: А\nДуняша: Б\nАня: В\nРаневская: Г\n'],
      'play.txt',
      { type: 'text/plain' },
    );
    fireEvent.change(screen.getByTestId('import-file'), { target: { files: [file] } });
    await waitFor(() => expect(parsePreview).toHaveBeenCalled());
    expect(await screen.findByText('Лопахин')).toBeInTheDocument();
    expect(screen.getByText('Дуняша')).toBeInTheDocument();
    expect(screen.getByText('Аня')).toBeInTheDocument();
    expect(screen.getByText('Раневская')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('import-next'));
    expect(screen.getByText(/How the text is parsed/)).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('import-next'));
    expect(screen.getByText(/Character voices/)).toBeInTheDocument();
    expect(screen.getByTestId('import-create')).toBeEnabled();
  });

  it('shows the server price for xAI formatting (pc-run-fixes #4), not the raw-text guess', async () => {
    estimatePreview.mockResolvedValue({
      chars: 6350, est_tokens_in: 2982, est_tokens_out: 2716, est_tokens_total: 6921, est_cost_usd: 0.013575,
      mode: 'format-only', model: 'grok-4.3-latest', chars_per_token: 2.9, price_table_placeholder: false,
      project_spent_usd: 0, project_budget_usd: 0, session_spent_usd: 0, daily_budget_usd: 0,
    });
    renderWizard();
    fireEvent.change(screen.getByTestId('import-name'), { target: { value: 'Вишнёвый сад' } });
    fireEvent.click(screen.getByTestId('import-next'));
    fireEvent.change(screen.getByTestId('import-text'), { target: { value: 'Лопахин. Отстань. Надоел.\nДуняша. Слушаю.' } });
    await waitFor(() => expect(estimatePreview).toHaveBeenCalled(), { timeout: 2000 });
    expect(estimatePreview.mock.calls[0][0]).toMatchObject({ mode: 'format-only' });
    fireEvent.click(screen.getByTestId('import-next'));
    const label = await screen.findByTestId('import-xai-estimate');
    await waitFor(() => expect(label).toHaveAttribute('data-source', 'server'));
    expect(label).toHaveTextContent('$0.014');
  });
});
