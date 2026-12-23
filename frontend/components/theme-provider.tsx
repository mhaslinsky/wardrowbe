'use client';

import * as React from 'react';
import { ThemeProvider as NextThemesProvider, useTheme } from 'next-themes';
import { type ThemeProviderProps } from 'next-themes/dist/types';
import { ACCENT_STORAGE_KEY, LOOK_BACKGROUNDS, showAccent, storedAccent } from '@/lib/look';

function LookSync() {
  const { resolvedTheme } = useTheme();

  React.useEffect(() => {
    showAccent(storedAccent());
    const follow = (event: StorageEvent) => {
      if (event.key === ACCENT_STORAGE_KEY) showAccent(storedAccent());
    };
    window.addEventListener('storage', follow);
    return () => window.removeEventListener('storage', follow);
  }, []);

  // The theme-color tags follow the device's mode, which a chosen mode overrides.
  React.useEffect(() => {
    if (resolvedTheme !== 'light' && resolvedTheme !== 'dark') return;
    document.querySelectorAll('meta[name="theme-color"]').forEach((tag) => {
      tag.setAttribute('content', LOOK_BACKGROUNDS[resolvedTheme]);
    });
  }, [resolvedTheme]);

  return null;
}

export function ThemeProvider({ children, ...props }: ThemeProviderProps) {
  return (
    <NextThemesProvider {...props}>
      <LookSync />
      {children}
    </NextThemesProvider>
  );
}
