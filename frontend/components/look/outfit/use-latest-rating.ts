'use client';

import { useRef, useState } from 'react';
import { useRateHistoryOutfit } from '@/lib/hooks/use-history';

/** One rating save at a time: the last choice wins, and it shows at once. */
export function useLatestRating(outfitId: string, saved: number | null, onError: () => void) {
  const rate = useRateHistoryOutfit(outfitId);
  const [wanted, setWanted] = useState<{ outfitId: string; rating: number | null }>();
  const latest = useRef(wanted);
  const running = useRef(false);
  // The mutation follows the page's outfit, so a choice made for another one is not sent.
  const shownId = useRef(outfitId);
  shownId.current = outfitId;

  const save = async (rating: number | null) => {
    latest.current = { outfitId, rating };
    setWanted(latest.current);
    if (running.current) return;
    running.current = true;
    let sent;
    do {
      sent = latest.current!;
      try {
        await rate.mutateAsync(sent.rating);
      } catch {
        if (latest.current === sent) onError();
      }
    } while (latest.current !== sent && latest.current!.outfitId === shownId.current);
    running.current = false;
    setWanted(undefined);
  };

  return { rating: wanted?.outfitId === outfitId ? wanted.rating : saved, save };
}
