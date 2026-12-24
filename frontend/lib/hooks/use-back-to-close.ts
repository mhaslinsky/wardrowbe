'use client';

import { useCallback, useEffect, useRef } from 'react';

const MARK = 'photoViewer';

type View = { current: { open: boolean; close: () => void } };

// There is one history, so every view shares one record of it and one popstate listener.
const views = new Set<View>();
// The view whose entry is ours to remove, and the address that entry was added on.
let holder: View | null = null;
let address = '';
// history.back() has been asked for and has not landed yet.
let leaving = false;
let restoration: ScrollRestoration | null = null;
let listening = false;

const marked = () => Boolean(window.history.state?.[MARK]);

// The router's own state is carried over, so going back restores this page without loading it.
function add(view: View) {
  holder = view;
  address = window.location.href;
  // Going back to an address with a #part, Chrome jumps to that part and loses the place.
  if (window.location.hash) {
    restoration ??= window.history.scrollRestoration;
    window.history.scrollRestoration = 'manual';
  }
  window.history.pushState({ ...window.history.state, [MARK]: true }, '');
}

function goBack() {
  leaving = true;
  window.history.back();
}

// Chrome reads the mode after popstate has run, so it goes back once that task is done.
function restoreScrolling() {
  setTimeout(() => {
    if (holder !== null || restoration === null) return;
    window.history.scrollRestoration = restoration;
    restoration = null;
  });
}

function release(view: View) {
  if (holder !== view) return;
  holder = null;
  // The router can rewrite the state and drop the mark; a new address means it has moved on.
  if (marked() || window.location.href === address) goBack();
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
    if (!leaving && !holder && marked()) goBack();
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
