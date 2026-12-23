'use client';

import { useEffect, useLayoutEffect, useRef, useState } from 'react';

const KEY = 'closet-places';
const KEPT = 20;

interface Place {
  view: string;
  pages: number;
  top: number;
}

// The place belongs to a history entry: Back finds it again, and a link makes a new entry without one.
function currentEntry(): string {
  const known = typeof window === 'undefined' ? undefined : window.history.state?.closetEntry;
  return known ?? Math.random().toString(36).slice(2);
}

function stamp(entry: string) {
  if (window.location.pathname !== '/dashboard/wardrobe' || window.history.state?.closetEntry === entry) return;
  window.history.replaceState({ ...window.history.state, closetEntry: entry }, '');
}

function savedPlaces(): Record<string, Place> {
  try {
    return JSON.parse(window.sessionStorage.getItem(KEY) ?? '{}') as Record<string, Place>;
  } catch {
    return {};
  }
}

function keepPlace(entry: string, place: Place) {
  const { [entry]: _old, ...others } = savedPlaces();
  const newest = [...Object.entries(others), [entry, place] as const].slice(-KEPT);
  try {
    window.sessionStorage.setItem(KEY, JSON.stringify(Object.fromEntries(newest)));
  } catch {
    return;
  }
}

/** How many pages the list holds, and the place in it, kept for the way back. */
export function useClosetPlace(view: string, loadedPages: number, address: string) {
  const [entry] = useState(currentEntry);
  const [start] = useState(() => {
    const place = typeof window === 'undefined' ? undefined : savedPlaces()[entry];
    return place?.view === view ? place : null;
  });
  const [state, setState] = useState({ view, pages: start?.pages ?? 1 });
  // A changed view starts at one page in the same render, so the old count never loads for it.
  const pages = state.view === view ? state.pages : 1;
  const pending = useRef(start);
  const top = useRef(start?.top ?? 0);
  const latest = useRef({ view, pages });
  latest.current = { view, pages };

  // The router writes its own state on each address change, so the stamp is put back after it.
  useEffect(() => stamp(entry), [entry, address]);

  const shown = useRef(view);
  useLayoutEffect(() => {
    if (shown.current === view) return;
    shown.current = view;
    pending.current = null;
    top.current = 0;
    window.scrollTo(0, 0);
  }, [view]);

  useLayoutEffect(() => {
    const place = pending.current;
    if (!place || loadedPages < place.pages) return;
    pending.current = null;
    window.scrollTo(0, place.top);
  }, [loadedPages]);

  useEffect(() => {
    const save = () => keepPlace(entry, { ...latest.current, top: top.current });
    const scrolled = () => {
      top.current = window.scrollY;
      stamp(entry);
      save();
    };
    window.addEventListener('scroll', scrolled, { passive: true });
    return () => {
      window.removeEventListener('scroll', scrolled);
      // The next screen may have reset the scroll already, so the last seen value is kept.
      save();
    };
  }, [entry]);

  return {
    pages,
    loadMore: () => setState({ view, pages: pages + 1 }),
  };
}
