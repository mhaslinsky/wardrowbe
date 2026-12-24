'use client';

import { useCallback, useEffect, useRef } from 'react';

const MARK = 'photoViewer';

const marked = () => Boolean(window.history.state?.[MARK]);

/**
 * Keeps one history entry while a view is open, so the phone's back gesture closes it.
 * Returns a function for a link that leaves the view by replacing that entry.
 */
export function useBackToClose(open: boolean, close: () => void) {
  // The address the entry was added on, while the entry is ours to remove.
  const added = useRef<string | null>(null);
  // history.back() has been asked for and has not landed yet.
  const leaving = useRef(false);
  const latest = useRef({ open, close });
  latest.current = { open, close };
  const restoration = useRef<ScrollRestoration | null>(null);

  // Chrome reads the mode after popstate has run, so it goes back once that task is done.
  const restoreScrolling = useCallback(() => {
    setTimeout(() => {
      if (added.current !== null || restoration.current === null) return;
      window.history.scrollRestoration = restoration.current;
      restoration.current = null;
    });
  }, []);

  // The router's own state is carried over, so going back restores this page without loading it.
  const add = useCallback(() => {
    added.current = window.location.href;
    // Going back to an address with a #part, Chrome jumps to that part and loses the place.
    if (window.location.hash) {
      restoration.current ??= window.history.scrollRestoration;
      window.history.scrollRestoration = 'manual';
    }
    window.history.pushState({ ...window.history.state, [MARK]: true }, '');
  }, []);

  const goBack = useCallback(() => {
    leaving.current = true;
    window.history.back();
  }, []);

  useEffect(() => {
    if (leaving.current) return;
    if (open) {
      if (added.current === null) add();
    } else if (added.current !== null) {
      // The router can rewrite the state and drop the mark; a new address means it has moved on.
      const onEntry = marked() || window.location.href === added.current;
      added.current = null;
      if (onEntry) goBack();
    }
  }, [open, add, goBack]);

  useEffect(() => {
    const moved = () => {
      restoreScrolling();
      if (leaving.current) {
        leaving.current = false;
        if (latest.current.open) add();
      } else if (latest.current.open) {
        added.current = null;
        latest.current.close();
      } else if (marked()) {
        // Forward onto an entry whose view is gone.
        goBack();
      }
    };
    window.addEventListener('popstate', moved);
    // A reload keeps the entry but not the view.
    if (!leaving.current && !latest.current.open && marked()) goBack();
    return () => window.removeEventListener('popstate', moved);
  }, [add, goBack, restoreScrolling]);

  return useCallback(() => {
    added.current = null;
    restoreScrolling();
  }, [restoreScrolling]);
}
