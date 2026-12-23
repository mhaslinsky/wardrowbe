'use client';

import { useEffect, useLayoutEffect, useRef, useState } from 'react';

const KEPT = 20;

interface Place {
  view: string;
  pages: number;
  top: number;
}

// The place belongs to a history entry: Back finds it again, and a link makes a new entry without one.
const newEntry = () => Math.random().toString(36).slice(2);

// The state can still be the page before's while this one first renders, so it names its page.
function entryOf(path: string): string | undefined {
  const kept = typeof window === 'undefined' ? undefined : window.history.state?.listEntry;
  return kept?.path === path ? kept.id : undefined;
}

const stateWith = (path: string, id: string) => ({ ...window.history.state, listEntry: { path, id } });

function stamp(path: string, entry: string) {
  if (window.location.pathname !== path || entryOf(path) === entry) return;
  window.history.replaceState(stateWith(path, entry), '');
}

function savedPlaces(key: string): Record<string, Place> {
  try {
    return JSON.parse(window.sessionStorage.getItem(key) ?? '{}') as Record<string, Place>;
  } catch {
    return {};
  }
}

function keepPlace(key: string, entry: string, place: Place) {
  const { [entry]: _old, ...others } = savedPlaces(key);
  const newest = [...Object.entries(others), [entry, place] as const].slice(-KEPT);
  try {
    window.sessionStorage.setItem(key, JSON.stringify(Object.fromEntries(newest)));
  } catch {
    return;
  }
}

/** How many pages the list holds, and the place in it, kept for the way back. */
export function useListPlace(
  { path, key }: { path: string; key: string },
  view: string,
  /** `all` says the list has no further page, so a kept count beyond it will never be reached. */
  loaded: { view: string; pages: number; all?: boolean },
  address: string,
  onLink: () => void,
) {
  const beforeLink = useRef(onLink);
  beforeLink.current = onLink;
  const [first] = useState(() => {
    const entry = entryOf(path) ?? newEntry();
    const place = typeof window === 'undefined' ? undefined : savedPlaces(key)[entry];
    return { entry, place: place?.view === view ? place : null };
  });
  const entry = useRef(first.entry);
  // `visit` restarts the return to a place when the entry changes and the page stays mounted.
  const [state, setState] = useState({ view, pages: first.place?.pages ?? 1, visit: 0 });
  // A changed view starts at one page in the same render, so the old count never loads for it.
  const pages = state.view === view ? state.pages : 1;
  const pending = useRef(first.place);
  const top = useRef(first.place?.top ?? 0);
  // A new visit counts one page while the cache may still hold more.
  const held = loaded.view === view ? Math.max(pages, loaded.pages) : pages;
  const latest = useRef({ view, pages: held });
  latest.current = { view, pages: held };

  // The router writes its own state on each address change, so the stamp is put back after it.
  useEffect(() => stamp(path, entry.current), [path, address]);

  const shown = useRef(view);
  useLayoutEffect(() => {
    if (shown.current === view) return;
    shown.current = view;
    // Back changes the view to the one whose place is waiting.
    if (pending.current?.view === view) return;
    pending.current = null;
    top.current = 0;
    window.scrollTo(0, 0);
  }, [view]);

  useLayoutEffect(() => {
    const place = pending.current;
    if (!place || place.view !== view || loaded.view !== view || (loaded.pages < place.pages && !loaded.all)) return;
    pending.current = null;
    window.scrollTo(0, place.top);
  }, [view, loaded, state.visit]);

  useEffect(() => {
    const save = () => keepPlace(key, entry.current, { ...latest.current, top: top.current });
    const scrolled = () => {
      top.current = window.scrollY;
      stamp(path, entry.current);
      save();
    };
    // Leaves the present entry for another, at its kept place or at the top.
    const arrive = (next: string) => {
      save();
      entry.current = next;
      const place = savedPlaces(key)[next] ?? null;
      pending.current = place;
      top.current = place?.top ?? 0;
      // The address, and with it the view, may arrive after this.
      setState((before) => ({ view: place?.view ?? latest.current.view, pages: place?.pages ?? 1, visit: before.visit + 1 }));
    };
    // The page's own link, pressed on the page: the router would reuse the entry and stay put.
    const pressed = (event: MouseEvent) => {
      const link = (event.target as Element).closest?.('a');
      if (link?.getAttribute('href') !== path) return;
      if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      beforeLink.current();
      const next = newEntry();
      arrive(next);
      window.history.pushState(stateWith(path, next), '');
      window.scrollTo(0, 0);
    };
    const moved = () => {
      const next = entryOf(path);
      if (next && next !== entry.current) arrive(next);
    };
    window.addEventListener('scroll', scrolled, { passive: true });
    window.addEventListener('popstate', moved);
    document.addEventListener('click', pressed, true);
    return () => {
      window.removeEventListener('scroll', scrolled);
      window.removeEventListener('popstate', moved);
      document.removeEventListener('click', pressed, true);
      // The next screen may have reset the scroll already, so the last seen value is kept.
      save();
    };
  }, [path, key]);

  return {
    pages,
    loadMore: () => setState((before) => ({ view, pages: held + 1, visit: before.visit })),
  };
}
