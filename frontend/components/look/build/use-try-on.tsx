'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import { api } from '@/lib/api';
import { previewErrorCode, useOutfitPreview, type OutfitPreview } from '@/lib/hooks/use-outfit-preview';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import type { Outfit } from '@/lib/hooks/use-outfits';

export interface TryAnswer {
  outfit: Outfit;
  only_try: boolean;
  saved: boolean;
  small_pieces_differ: boolean;
}

/** One tap on one set of pieces. */
interface Ask {
  run: number;
  /** Whether its picture takes the screen once there is one. */
  open: boolean;
  answer?: TryAnswer;
  refused?: 'failed' | 'conflict';
}

interface Drawing {
  preview?: OutfitPreview | null;
  pending: boolean;
  failed: boolean;
  missingPhoto: boolean;
  piecesChanged: boolean;
  redraw: () => void;
}

/** Holds one drawing for as long as the screen is open, whatever pieces it shows meanwhile. */
function Watcher({ id, answer, onChange }: { id: string; answer: TryAnswer; onChange: (id: string, drawing: Drawing) => void }) {
  const hook = useOutfitPreview(answer.outfit.id, answer.outfit.items.map((item) => item.id));
  const { preview, error, missingPhoto, piecesChanged, draw } = hook;
  const [asked, setAsked] = useState(false);
  const started = useRef(false);
  useEffect(() => {
    let disposed = false;
    queueMicrotask(() => {
      if (disposed || started.current) return;
      started.current = true;
      void draw().finally(() => setAsked(true));
    });
    return () => { disposed = true; };
  }, [draw]);
  const pending = !asked || hook.pending;
  const redraw = useRef(draw);
  redraw.current = draw;
  useEffect(() => {
    onChange(id, { preview, pending, failed: error, missingPhoto, piecesChanged, redraw: () => void redraw.current(true) });
  }, [id, preview, pending, error, missingPhoto, piecesChanged, onChange]);
  return null;
}

export function useTryOn(itemIds: string[], occasion: string | null) {
  useSetTokenIfAvailable();
  const key = [...itemIds].sort().join();
  const [asks, setAsks] = useState<Record<string, Ask>>({});
  const [drawings, setDrawings] = useState<Record<string, Drawing>>({});
  const asking = useRef(new Set<string>());
  const runs = useRef(0);
  const report = useCallback((id: string, drawing: Drawing) => setDrawings((previous) => ({ ...previous, [id]: drawing })), []);

  const ask = asks[key];
  const drawing = ask?.answer ? drawings[`${key}:${ask.run}`] : undefined;
  const pending = !!ask && !ask.refused && (!ask.answer || !drawing || drawing.pending);

  // A picture left behind waits for another tap; one still being drawn is shown when it lands.
  const state = useRef({ asks, drawings });
  state.current = { asks, drawings };
  useEffect(() => {
    setAsks((previous) => Object.fromEntries(Object.entries(previous).map(([other, entry]) => {
      const current = state.current.drawings[`${other}:${entry.run}`];
      return [other, { ...entry, open: other === key && (!current || current.pending) }];
    })));
  }, [key]);
  // A finished drawing off the screen is let go; a tap finds its picture again.
  useEffect(() => {
    setAsks((previous) => {
      const kept = Object.entries(previous).filter(([other, entry]) => (
        other === key || (!entry.refused && (drawings[`${other}:${entry.run}`]?.pending ?? true))
      ));
      return kept.length === Object.keys(previous).length ? previous : Object.fromEntries(kept);
    });
  }, [key, drawings, asks]);

  const see = () => {
    if (!key || pending || asking.current.has(key)) return;
    asking.current.add(key);
    const run = ++runs.current;
    setAsks((previous) => ({ ...previous, [key]: { run, open: true } }));
    const settle = (result: Partial<Ask>) => setAsks((previous) => (
      previous[key]?.run === run ? { ...previous, [key]: { ...previous[key], ...result } } : previous
    ));
    void api.post<TryAnswer>('/outfits/try', { items: itemIds, ...(occasion ? { occasion } : {}) })
      .then(
        (answer) => settle({ answer }),
        (error) => settle({ refused: previewErrorCode(error) === 'PREVIEW_IN_PROGRESS' ? 'conflict' : 'failed' })
      )
      .finally(() => asking.current.delete(key));
  };

  const preview = drawing && !drawing.piecesChanged ? drawing.preview : null;
  return {
    see,
    pending,
    answer: ask?.answer,
    preview,
    shown: !!(ask?.open && preview),
    failed: ask?.refused === 'failed' || !!(drawing?.failed && !drawing.piecesChanged),
    conflict: ask?.refused === 'conflict',
    missingPhoto: !!drawing?.missingPhoto,
    piecesChanged: !!drawing?.piecesChanged,
    redraw: () => drawing?.redraw(),
    close: () => setAsks((previous) => (previous[key] ? { ...previous, [key]: { ...previous[key], open: false } } : previous)),
    reset: () => { setAsks({}); setDrawings({}); },
    watchers: Object.entries(asks).map(([other, entry]) => entry.answer && (
      <Watcher key={`${other}:${entry.run}`} id={`${other}:${entry.run}`} answer={entry.answer} onChange={report} />
    )),
  };
}
