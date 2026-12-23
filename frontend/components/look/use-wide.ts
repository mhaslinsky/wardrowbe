'use client';

import { useSyncExternalStore } from 'react';

// Tailwind's lg, where the filters stand beside the grid instead of over it.
const QUERY = '(min-width: 1024px)';

function subscribe(changed: () => void) {
  const media = window.matchMedia(QUERY);
  media.addEventListener('change', changed);
  return () => media.removeEventListener('change', changed);
}

export function useWide(): boolean {
  return useSyncExternalStore(subscribe, () => window.matchMedia(QUERY).matches, () => false);
}
