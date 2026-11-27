import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api } from '@/api/client';
import type { SystemStatus, XaiSettings } from '@/types/models';

interface AppState {
  settings: XaiSettings | null;
  status: SystemStatus | null;
  theme: 'dark' | 'light';
  refreshSettings: () => Promise<void>;
  patchSettings: (patch: Partial<XaiSettings>) => Promise<void>;
  toggleTheme: () => void;
}

const Ctx = createContext<AppState | null>(null);

export function AppStateProvider({ children }: { children: ReactNode }) {
  const [settings, setSettings] = useState<XaiSettings | null>(null);
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [theme, setTheme] = useState<'dark' | 'light'>('dark');

  const refreshSettings = useCallback(async () => {
    const [s, st] = await Promise.all([api.getXaiSettings(), api.getSystemStatus()]);
    setSettings(s);
    setStatus(st);
  }, []);

  const patchSettings = useCallback(async (patch: Partial<XaiSettings>) => {
    const next = await api.updateXaiSettings(patch);
    setSettings(next);
  }, []);

  useEffect(() => {
    void refreshSettings();
  }, [refreshSettings]);

  const toggleTheme = useCallback(() => {
    setTheme((t) => (t === 'dark' ? 'light' : 'dark'));
  }, []);

  const value = useMemo(
    () => ({ settings, status, theme, refreshSettings, patchSettings, toggleTheme }),
    [settings, status, theme, refreshSettings, patchSettings, toggleTheme],
  );

  return (
    <Ctx.Provider value={value}>
      <div className={theme === 'light' ? 'theme-light' : undefined} style={{ height: '100%', minHeight: '100%' }}>
        {children}
      </div>
    </Ctx.Provider>
  );
}

export function useAppState(): AppState {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error('useAppState outside provider');
  return ctx;
}
