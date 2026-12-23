'use client';

import type { CSSProperties } from 'react';
import { useTheme } from 'next-themes';
import { Toaster } from 'sonner';

const KINDS = [
  ['success', 'success'],
  ['error', 'danger'],
  ['warning', 'warning'],
  ['info', 'information'],
] as const;

// Sonner's own variables, set inline so that they beat its built-in light and dark colors.
const COLORS = Object.fromEntries([
  ['--normal-bg', 'hsl(var(--popover))'],
  ['--normal-text', 'hsl(var(--popover-foreground))'],
  ['--normal-border', 'hsl(var(--border))'],
  ...KINDS.flatMap(([kind, token]) => [
    [`--${kind}-bg`, 'hsl(var(--popover))'],
    [`--${kind}-text`, `hsl(var(--${token}))`],
    [`--${kind}-border`, `hsl(var(--${token}))`],
  ]),
]) as CSSProperties;

export function ThemeToaster() {
  const { resolvedTheme } = useTheme();
  return <Toaster richColors position="top-center" theme={resolvedTheme === 'dark' ? 'dark' : 'light'} style={COLORS} />;
}
