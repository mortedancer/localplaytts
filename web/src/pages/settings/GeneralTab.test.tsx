import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import GeneralTab from './GeneralTab';
import { LocaleProvider } from '@/i18n/LocaleProvider';

const patchSettings = vi.fn(async () => undefined);
let settings: Record<string, unknown> = {};

vi.mock('@/store/AppState', () => ({
  useAppState: () => ({
    settings,
    patchSettings,
    theme: 'dark',
    toggleTheme: vi.fn(),
    refreshSettings: vi.fn(),
    status: { backend: 'qwen' },
  }),
}));
vi.mock('@/api/xai-flow', () => ({ getPublicSettings: vi.fn(async () => ({ data_dir: 'D:/data' })) }));
vi.mock('@/api/client', () => ({ api: { unloadGpu: vi.fn() } }));
vi.mock('./RunpodPanel', () => ({ default: () => <div data-testid="runpod-panel" /> }));

describe('GeneralTab — Qwen knobs (pc-run-fixes #3)', () => {
  beforeEach(() => {
    patchSettings.mockClear();
    settings = { qwen_model_size: '1.7B', qwen_fast_code_predictor: false, qwen_talker_graph: false, qwen_stress_lora_enabled: true, tts_validate_enabled: true, tts_retry_attempts: 2 };
  });

  it('shows safe defaults: accelerations off, talker graph locked, LoRA and check on', () => {
    render(<LocaleProvider><GeneralTab /></LocaleProvider>);
    expect(screen.getByTestId('qwen-fast-code-predictor')).not.toBeChecked();
    expect(screen.getByTestId('qwen-talker-graph')).toBeDisabled();
    expect(screen.getByTestId('qwen-stress-lora-enabled')).toBeChecked();
    expect(screen.getByTestId('tts-validate-enabled')).toBeChecked();
    expect(screen.getByTestId('tts-retry-attempts')).toHaveValue(2);
  });

  it('patches the settings keys', () => {
    render(<LocaleProvider><GeneralTab /></LocaleProvider>);
    fireEvent.click(screen.getByTestId('qwen-fast-code-predictor'));
    expect(patchSettings).toHaveBeenCalledWith({ qwen_fast_code_predictor: true });
    fireEvent.click(screen.getByTestId('qwen-stress-lora-enabled'));
    expect(patchSettings).toHaveBeenCalledWith({ qwen_stress_lora_enabled: false });
    fireEvent.change(screen.getByTestId('tts-retry-attempts'), { target: { value: '9' } });
    expect(patchSettings).toHaveBeenCalledWith({ tts_retry_attempts: 5 });
  });
});

describe('GeneralTab — TTS backend (pc-run-fixes #6)', () => {
  beforeEach(() => patchSettings.mockClear());

  it('saves the backend and tells that it applies after an API restart', () => {
    settings = { tts_backend: 'mock', tts_backend_source: 'settings', tts_backend_saved: 'qwen', tts_backend_restart_required: true };
    render(<LocaleProvider><GeneralTab /></LocaleProvider>);
    expect(screen.getByTestId('tts-backend')).toHaveValue('qwen');
    expect(screen.getByTestId('tts-backend-restart')).toHaveTextContent('manage.ps1 restart api');
    fireEvent.change(screen.getByTestId('tts-backend'), { target: { value: 'mock' } });
    expect(patchSettings).toHaveBeenCalledWith({ tts_backend: 'mock' });
  });

  it('warns when the env variable pins the backend', () => {
    settings = { tts_backend: 'qwen', tts_backend_source: 'env', tts_backend_saved: '' };
    render(<LocaleProvider><GeneralTab /></LocaleProvider>);
    expect(screen.getByTestId('tts-backend-env')).toHaveTextContent('LOCALPLAYTTS_TTS_BACKEND');
    expect(screen.queryByTestId('tts-backend-restart')).toBeNull();
  });
});

describe('GeneralTab — garble detector with a time estimate (pc-run-fixes-5 #3)', () => {
  beforeEach(() => {
    patchSettings.mockClear();
  });

  it('enabling the detector patches the setting; no estimate while it is off', () => {
    settings = { tts_garble_check_enabled: false };
    render(<LocaleProvider><GeneralTab /></LocaleProvider>);
    expect(screen.queryByTestId('garble-asr-estimate')).toBeNull();
    fireEvent.click(screen.getByTestId('garble-enabled'));
    expect(patchSettings).toHaveBeenCalledWith({ tts_garble_check_enabled: true });
  });

  it('shows ~12.5 s per line on CPU when ASR is on', () => {
    settings = { tts_garble_check_enabled: true, tts_garble_asr_model: 'medium', tts_garble_asr_device: 'cpu' };
    render(<LocaleProvider><GeneralTab /></LocaleProvider>);
    const est = screen.getByTestId('garble-asr-estimate');
    expect(est).toHaveTextContent('≈12.5 s per line on CPU');
    expect(est).toHaveTextContent('+≈15 min');
  });

  it('warns that heuristics alone miss garble when no model is set', () => {
    settings = { tts_garble_check_enabled: true, tts_garble_asr_model: '' };
    render(<LocaleProvider><GeneralTab /></LocaleProvider>);
    expect(screen.getByTestId('garble-asr-estimate')).toHaveTextContent(/heuristics/);
  });
});

describe('GeneralTab — runpod_fish backend (runpod-fish)', () => {
  beforeEach(() => patchSettings.mockClear());

  it('offers runpod_fish and saves it for the next API start', () => {
    settings = { tts_backend: 'mock', tts_backend_source: 'settings', tts_backend_saved: '' };
    render(<LocaleProvider><GeneralTab /></LocaleProvider>);
    expect(screen.getByRole('option', { name: /runpod_fish/ })).toBeInTheDocument();
    fireEvent.change(screen.getByTestId('tts-backend'), { target: { value: 'runpod_fish' } });
    expect(patchSettings).toHaveBeenCalledWith({ tts_backend: 'runpod_fish' });
    expect(screen.getByTestId('runpod-panel')).toBeInTheDocument();
  });
});
