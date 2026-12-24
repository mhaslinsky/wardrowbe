'use client';

import { useCallback, useEffect, useRef } from 'react';

const MARK = 'photoViewer';

type View = { current: { open: boolean; close: () => void } };

// There is one history, so every view shares one record of it and one popstate listener.
const views = new Set<View>();
// The view on the current entry, and the address of the entry underneath.
let holder: View | null = null;
let address = '';
// history.back() has been asked for and has not landed yet.
let leaving = false;
let restoration: ScrollRestoration | null = null;
let listening = false;
let watching = false;

const marked = () => Boolean(window.history.state?.[MARK]);
// A page's own write can copy the state it found, mark included.
const unmarked = (data: unknown) => (data && typeof data === 'object' ? { ...data, [MARK]: undefined } : data);

// Every write passes through here, so a held entry stays ours through the router's rewrites
// and is given up only when the address changes.
function watchWrites() {
  if (watching) return;
  watching = true;
  const push = window.history.pushState.bind(window.history);
  const replace = window.history.replaceState.bind(window.history);
  window.history.pushState = (data, unused, url) => {
    if (!holder) return push(data, unused, url);
    // A page arriving under an open view takes the view's entry, leaving none behind it.
    replace(unmarked(data), unused, url);
    disown(holder);
  };
  window.history.replaceState = (data, unused, url) => {
    const view = holder;
    if (!view) return replace(data, unused, url);
    const moved = url != null && new URL(url, window.location.href).href !== window.location.href;
    const kept = !moved && marked();
    replace(kept ? { ...data, [MARK]: window.history.state[MARK] } : unmarked(data), unused, url);
    if (moved) disown(view);
  };
}

function disown(view: View) {
  holder = null;
  restoreScrolling();
  // The router writes from an insertion effect, where React takes no updates.
  queueMicrotask(() => view.current.close());
}

// The router's own state is carried over, so going back restores this page without loading it.
function add(view: View) {
  watchWrites();
  address = window.location.href;
  // The mark holds the scroll mode to put back, which a reload would otherwise forget.
  const mode = restoration ?? window.history.scrollRestoration ?? 'auto';
  // Going back to an address with a #part, Chrome jumps to that part and loses the place.
  if (window.location.hash) {
    restoration = mode;
    window.history.scrollRestoration = 'manual';
  }
  window.history.pushState({ ...window.history.state, [MARK]: mode }, '');
  holder = view;
}

function goBack() {
  leaving = true;
  window.history.back();
}

// Chrome reads the mode after popstate has run, so it goes back once that task is done.
// Each entry has its own mode, so it is kept until the entry underneath has had it.
function restoreScrolling() {
  setTimeout(() => {
    if (holder !== null || restoration === null) return;
    window.history.scrollRestoration = restoration;
    if (!marked() && window.location.href === address) restoration = null;
  });
}

function release(view: View) {
  if (holder !== view) return;
  holder = null;
  goBack();
}

function moved() {
  restoreScrolling();
  if (leaving) {
    leaving = false;
    const waiting = Array.from(views).find((view) => view.current.open);
    if (waiting) add(waiting);
  } else if (holder) {
    const view = holder;
    holder = null;
    view.current.close();
  } else if (marked()) {
    // Forward onto an entry whose view is gone.
    goBack();
  }
}

/**
 * Keeps one history entry while a view is open, so the phone's back gesture closes it.
 * Returns a function for a link that leaves the view by replacing that entry.
 */
export function useBackToClose(open: boolean, close: () => void) {
  const view = useRef({ open, close });
  view.current = { open, close };

  useEffect(() => {
    // Added once and kept: a step back can still be on its way when the last view unmounts.
    if (!listening) {
      window.addEventListener('popstate', moved);
      listening = true;
    }
    views.add(view);
    // A reload keeps the entry but not the view.
    if (!leaving && !holder && marked()) {
      restoration ??= window.history.state[MARK] as ScrollRestoration;
      address = window.location.href;
      goBack();
    }
    return () => {
      views.delete(view);
      release(view);
    };
  }, []);

  useEffect(() => {
    if (!open) release(view);
    else if (!leaving && holder !== view) add(view);
  }, [open]);

  return useCallback(() => {
    if (holder === view) holder = null;
    restoreScrolling();
  }, []);
}
