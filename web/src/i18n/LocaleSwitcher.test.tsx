import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { LocaleProvider } from './LocaleProvider';
import LocaleSwitcher from './LocaleSwitcher';
import { LOCALE_STORAGE_KEY, setActiveLocale } from './index';

const patchSettings = vi.fn(async () => undefined);
let settings: Record<string, unknown> = { ui_locale: 'en' };

vi.mock('@/store/AppState', () => ({
  useAppState: () => ({
    settings,
    patchSettings,
  }),
}));

function renderSwitch() {
  return render(
    <LocaleProvider>
      <LocaleSwitcher />
    </LocaleProvider>,
  );
}

describe('LocaleSwitcher', () => {
  beforeEach(() => {
    patchSettings.mockClear();
    settings = { ui_locale: 'en' };
    localStorage.removeItem(LOCALE_STORAGE_KEY);
    setActiveLocale('en');
  });

  it('defaults to English labels', () => {
    renderSwitch();
    expect(screen.getByTestId('ui-locale-switch')).toHaveTextContent('Interface language');
    expect(screen.getByTestId('ui-locale-en')).toBeChecked();
    expect(screen.getByTestId('ui-locale-ru')).not.toBeChecked();
  });

  it('switches to Russian, persists to settings and localStorage', () => {
    renderSwitch();
    fireEvent.click(screen.getByTestId('ui-locale-ru'));
    expect(patchSettings).toHaveBeenCalledWith({ ui_locale: 'ru' });
    expect(localStorage.getItem(LOCALE_STORAGE_KEY)).toBe('ru');
    expect(screen.getByTestId('ui-locale-switch')).toHaveTextContent('Язык интерфейса');
    expect(document.documentElement.lang).toBe('ru');
  });
});
