'use client';

import { useEffect, useRef } from 'react';

/** Brings a part into view when the address names it. The browser looks for it before it is loaded. */
export function useScrollToHash<Part extends HTMLElement>(id: string) {
  const part = useRef<Part>(null);
  useEffect(() => {
    if (window.location.hash === `#${id}`) part.current?.scrollIntoView({ block: 'start' });
  }, [id]);
  return part;
}
