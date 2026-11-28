import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { useAppState } from '@/store/AppState';
import {
  getLocale,
  parseLocale,
  setActiveLocale,
  translate,
  type Locale,
} from './index';

interface LocaleCtx {
  locale: Locale;
  setLocale: (locale: Locale) => Promise<void>;
  t: (key: string, vars?: Record<string, string | number | null | undefined>) => string;
}

const Ctx = createContext<LocaleCtx | null>(null);

export function LocaleProvider({ children }: { children: ReactNode }) {
  const { settings, patchSettings } = useAppState();
  const [locale, setLocaleState] = useState<Locale>(() => getLocale());

  useEffect(() => {
    if (!settings) return;
    // Only apply a persisted value. Missing ui_locale in a partial test mock must
    // not clobber a locale the test (or localStorage) already set. The live API
    // always includes the default «en».
    if (settings.ui_locale == null || settings.ui_locale === '') return;
    const next = parseLocale(settings.ui_locale);
    if (next !== locale) {
      setLocaleState(next);
      setActiveLocale(next);
    }
  }, [settings, settings?.ui_locale]); // eslint-disable-line react-hooks/exhaustive-deps

  const setLocale = useCallback(async (next: Locale) => {
    setLocaleState(next);
    setActiveLocale(next);
    await patchSettings({ ui_locale: next });
  }, [patchSettings]);

  const value = useMemo<LocaleCtx>(() => ({
    locale,
    setLocale,
    t: (key, vars) => translate(locale, key, vars),
  }), [locale, setLocale]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useLocale(): LocaleCtx {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error('useLocale outside LocaleProvider');
  return ctx;
}

/** For chrome that may render in tests without a provider. */
export function useT(): (key: string, vars?: Record<string, string | number | null | undefined>) => string {
  const ctx = useContext(Ctx);
  if (ctx) return ctx.t;
  return (key, vars) => translate(getLocale(), key, vars);
}

export function useLocaleOptional(): { locale: Locale; t: LocaleCtx['t'] } {
  const ctx = useContext(Ctx);
  const locale = ctx?.locale ?? getLocale();
  const tFn = ctx?.t ?? ((key, vars) => translate(locale, key, vars));
  return { locale, t: tFn };
}
