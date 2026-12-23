'use client';

import * as React from 'react';
import { ThemeProvider as NextThemesProvider, useTheme } from 'next-themes';
import { type ThemeProviderProps } from 'next-themes/dist/types';
import { ACCENT_STORAGE_KEY, LOOK_BACKGROUNDS, showAccent, shownAccent, storedAccent } from '@/lib/look';

function LookSync() {
  const { resolvedTheme } = useTheme();

  React.useEffect(() => {
    // Storage may not hold the accent in use, so the page keeps its own when there is none.
    const sync = () => showAccent(storedAccent() ?? shownAccent());
    const follow = (event: StorageEvent) => {
      if (event.key === ACCENT_STORAGE_KEY) sync();
    };
    window.addEventListener('storage', follow);
    // Read after listening: another tab may have chosen since the head script ran.
    sync();
    return () => window.removeEventListener('storage', follow);
  }, []);

  // The theme-color tags carry the device's mode, and Next renders them again on navigation.
  React.useEffect(() => {
    if (resolvedTheme !== 'light' && resolvedTheme !== 'dark') return;
    const color = LOOK_BACKGROUNDS[resolvedTheme];
    const paint = () => {
      document.querySelectorAll('meta[name="theme-color"]').forEach((tag) => {
        if (tag.getAttribute('content') !== color) tag.setAttribute('content', color);
      });
    };
    paint();
    const observer = new MutationObserver(paint);
    observer.observe(document.head, { childList: true, subtree: true, attributeFilter: ['content'] });
    return () => observer.disconnect();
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
