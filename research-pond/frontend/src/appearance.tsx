import { createContext, useContext, useLayoutEffect, useState, useSyncExternalStore } from 'react';
import type { ReactNode } from 'react';

export const MODES = ['system', 'light', 'dark'] as const;
export const PALETTES = {
  atlas: 'Pond Current',
  slate: 'Blue Slate',
  iris: 'Iris',
  sandstone: 'Sandstone',
} as const;

export type Mode = typeof MODES[number];
export type Palette = keyof typeof PALETTES;
type ColorMode = Exclude<Mode, 'system'>;
type Preferences = { mode: Mode; palette: Palette };
type Appearance = Preferences & {
  colorMode: ColorMode;
  setMode: (mode: Mode) => void;
  setPalette: (palette: Palette) => void;
};

const STORAGE_KEY = 'atlas.appearance';
const defaults: Preferences = { mode: 'system', palette: 'atlas' };
const systemScheme = window.matchMedia('(prefers-color-scheme: dark)');
const Context = createContext<Appearance | null>(null);

function subscribe(onChange: () => void) {
  systemScheme.addEventListener('change', onChange);
  return () => systemScheme.removeEventListener('change', onChange);
}

function prefersDark() {
  return systemScheme.matches;
}

function resolveMode(mode: Mode, dark: boolean): ColorMode {
  return mode === 'system' ? (dark ? 'dark' : 'light') : mode;
}

function applyAppearance(colorMode: ColorMode, palette: Palette) {
  const root = document.documentElement;
  root.dataset.colorMode = colorMode;
  root.dataset.palette = palette;
  const themeColor = document.querySelector('meta[name="theme-color"]');
  themeColor?.setAttribute('content', getComputedStyle(root).getPropertyValue('--sidebar').trim());
}

export function initializeAppearance(): Preferences {
  let settings = defaults;
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? 'null');
    if (saved) {
      settings = {
        mode: MODES.includes(saved.mode) ? saved.mode : defaults.mode,
        palette: Object.hasOwn(PALETTES, saved.palette) ? saved.palette : defaults.palette,
      };
    }
  } catch {
    // Appearance still works when the browser disables storage.
  }
  applyAppearance(resolveMode(settings.mode, prefersDark()), settings.palette);
  return settings;
}

export function AppearanceProvider({ initial, children }: { initial: Preferences; children: ReactNode }) {
  const [{ mode, palette }, setPreferences] = useState(initial);
  const colorMode = resolveMode(mode, useSyncExternalStore(subscribe, prefersDark));

  useLayoutEffect(() => {
    applyAppearance(colorMode, palette);
  }, [colorMode, palette]);

  function update(next: Preferences) {
    setPreferences(next);
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(next)); } catch { /* Keep the live preview. */ }
  }

  return <Context.Provider value={{
    mode, palette, colorMode,
    setMode: value => update({ mode: value, palette }),
    setPalette: value => update({ mode, palette: value }),
  }}>{children}</Context.Provider>;
}

export function useAppearance() {
  const appearance = useContext(Context);
  if (!appearance) throw new Error('AppearanceProvider is required.');
  return appearance;
}
