'use client';

import { useMutationState, useQueryClient } from '@tanstack/react-query';
import { ratingKey, useRateHistoryOutfit } from '@/lib/hooks/use-history';

/** The stars of one outfit: the newest choice still being saved, else the saved rating. */
export function useLatestRating(outfitId: string, saved: number | null, onError: () => void) {
  const client = useQueryClient();
  const rate = useRateHistoryOutfit(outfitId);
  const unsettled = useMutationState({
    filters: { mutationKey: ratingKey(outfitId), exact: true, status: 'pending' },
    select: (mutation) => mutation.state.variables as number | null,
  });

  const save = async (rating: number | null) => {
    const choices = () => client.getMutationCache().findAll({ mutationKey: ratingKey(outfitId), exact: true });
    const saving = rate.mutateAsync(rating);
    const mine = choices().at(-1);
    // A failure matters only while nothing newer has replaced the choice.
    await saving.catch(() => { if (choices().at(-1) === mine) onError(); });
  };

  return { rating: unsettled.length ? unsettled[unsettled.length - 1] : saved, save };
}
