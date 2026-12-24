'use client';

import { useEffect, useRef } from 'react';

/** Brings a part into view when the address names it. The browser looks for it before it is loaded.
 * A part that loads its own content is `ready` once that is there: before, the page can be too short to scroll. */
export function useScrollToHash<Part extends HTMLElement>(id: string, ready = true) {
  const part = useRef<Part>(null);
  useEffect(() => {
    if (ready && window.location.hash === `#${id}`) part.current?.scrollIntoView({ block: 'start' });
  }, [id, ready]);
  return part;
}
