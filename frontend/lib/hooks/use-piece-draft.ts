'use client';

import { useCallback, useMemo, useSyncExternalStore } from 'react';

export interface DraftFields { notes: string; link: string }
/** What was typed, and the saved words it was typed over. The id tells one opening of the form from the next. */
export interface PieceDraft extends DraftFields { id: string; base: DraftFields }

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

export const isWebLink = (link: string) => /^https?:\/\/[^\s/]/i.test(link);

/** Only what the person changed, so an untouched field cannot undo another edit. */
export function draftFields({ notes, link, base }: PieceDraft) {
  return {
    ...(notes !== base.notes && { notes: notes.trim() || null }),
    ...(link.trim() !== base.link && { source_url: link.trim() || null }),
  };
}

/** After `sent` was saved: a draft opened since then is left alone. */
export function settleDraft(itemId: string, sent: PieceDraft) {
  const now = readPieceDraft(itemId);
  if (!now || now.id !== sent.id) return;
  const unchanged = now.notes === sent.notes && now.link === sent.link;
  writePieceDraft(itemId, unchanged ? null : { ...now, base: { notes: sent.notes, link: sent.link } });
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
