'use client';

import { useCallback, useMemo, useSyncExternalStore } from 'react';

export interface DraftFields { notes: string; link: string }
/** What was typed, and the saved words it was typed over. */
export interface PieceDraft extends DraftFields { base: DraftFields }

// Used only where session storage refuses the draft.
const unstored = new Map<string, string>();
const listeners = new Set<() => void>();
const storageKey = (itemId: string) => `wishlist-draft:${itemId}`;

function readRaw(itemId: string) {
  const kept = unstored.get(storageKey(itemId));
  if (kept !== undefined) return kept;
  try {
    return sessionStorage.getItem(storageKey(itemId));
  } catch {
    return null;
  }
}

function parse(raw: string | null): PieceDraft | null {
  if (!raw) return null;
  try {
    const draft = JSON.parse(raw);
    return typeof draft?.notes === 'string' && typeof draft.link === 'string' && draft.base ? draft : null;
  } catch {
    return null;
  }
}

export const readPieceDraft = (itemId: string) => parse(readRaw(itemId));

export function writePieceDraft(itemId: string, draft: PieceDraft | null) {
  const key = storageKey(itemId);
  unstored.delete(key);
  try {
    if (draft) sessionStorage.setItem(key, JSON.stringify(draft));
    else sessionStorage.removeItem(key);
  } catch {
    if (draft) unstored.set(key, JSON.stringify(draft));
  }
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function usePieceDraft(itemId: string) {
  const raw = useSyncExternalStore(subscribe, () => readRaw(itemId), () => null);
  const draft = useMemo(() => parse(raw), [raw]);
  const setDraft = useCallback((next: PieceDraft | null) => writePieceDraft(itemId, next), [itemId]);
  return [draft, setDraft] as const;
}
