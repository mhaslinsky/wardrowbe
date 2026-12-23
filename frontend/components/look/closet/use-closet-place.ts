'use client';

import { useEffect, useLayoutEffect, useRef, useState } from 'react';

const KEY = 'closet-place';

interface Place {
  view: string;
  pages: number;
  top: number;
}

function savedPlace(view: string): Place | null {
  try {
    const place = JSON.parse(window.sessionStorage.getItem(KEY) ?? 'null') as Place | null;
    return place?.view === view ? place : null;
  } catch {
    return null;
  }
}

/** How many pages the list holds, and the place in it, kept for the way back. */
export function useClosetPlace(view: string, loadedPages: number) {
  const [start] = useState(() => savedPlace(view));
  const [state, setState] = useState({ view, pages: start?.pages ?? 1 });
  // A changed view starts at one page in the same render, so the old count never loads for it.
  const pages = state.view === view ? state.pages : 1;
  const pending = useRef(start);
  const top = useRef(start?.top ?? 0);
  const latest = useRef({ view, pages });
  latest.current = { view, pages };

  useLayoutEffect(() => {
    const place = pending.current;
    if (!place || loadedPages < place.pages) return;
    pending.current = null;
    window.scrollTo(0, place.top);
  }, [loadedPages]);

  useEffect(() => {
    const save = () => {
      try {
        window.sessionStorage.setItem(KEY, JSON.stringify({ ...latest.current, top: top.current }));
      } catch {
        return;
      }
    };
    const scrolled = () => {
      top.current = window.scrollY;
      save();
    };
    window.addEventListener('scroll', scrolled, { passive: true });
    return () => {
      window.removeEventListener('scroll', scrolled);
      // The next screen may have reset the scroll already, so the last seen value is kept.
      save();
    };
  }, []);

  return {
    pages,
    loadMore: () => setState({ view, pages: pages + 1 }),
  };
}
