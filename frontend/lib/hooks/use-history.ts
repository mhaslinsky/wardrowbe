import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { API_BASE_PATH, ApiError, api, getAccessToken } from '@/lib/api';
import { invalidateEveryItemWearCache, invalidateOutfitCaches } from './cache-invalidation';
import { queryKeys } from './query-keys';
import { useSetTokenIfAvailable } from './use-session-token';

export type HistoryWear = {
  id: string;
  local_date: string;
  note: string | null;
  items: { id: string; name: string | null; type: string; thumbnail_url: string | null }[];
  photos: { urls: { image_url?: string; medium_url?: string; thumbnail_url?: string } }[];
};

export type HistoryOutfit = {
  id: string;
  name: string | null;
  rating: number | null;
  wears: HistoryWear[];
};

type OutfitsPage = { outfits: HistoryOutfit[]; has_more: boolean };
type HistoryRow = { outfit: HistoryOutfit; wear: HistoryWear };
export type WashItem = { id: string; name: string | null };

export function useHistory() {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.outfitWearHistory,
    enabled: status !== 'loading',
    meta: { toastsOwnErrors: true },
    queryFn: async ({ signal }) => {
      const outfits: HistoryOutfit[] = [];
      let page = 1;
      while (true) {
        const result = await api.get<OutfitsPage>('/outfit-records', {
          signal,
          params: { page: String(page), page_size: '100' },
        });
        outfits.push(...result.outfits);
        if (!result.has_more) break;
        if (!result.outfits.length) throw new Error('Incomplete outfit page');
        page += 1;
      }
      return outfits.flatMap((outfit) => outfit.wears.map((wear) => ({ outfit, wear })))
        .sort((left, right) => right.wear.local_date.localeCompare(left.wear.local_date));
    },
  });
}

export const ratingKey = (outfitId: string) => ['rate-outfit', outfitId];

async function putRating(outfitId: string, rating: number | null) {
  const token = getAccessToken();
  const response = await fetch(`${API_BASE_PATH}/outfits/${outfitId}/rating`, {
    method: 'PUT',
    body: JSON.stringify({ rating }),
    credentials: 'include',
    keepalive: true,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  });
  if (!response.ok) throw new Error('Rating request failed');
}

/** Saves one outfit's rating, one request at a time, whether or not a page is still asking. */
function createSaver(outfitId: string) {
  let wanted: number | null = null;
  let known: number | null | undefined;
  let sending: number | null | undefined;
  let left: { rating: number | null; request: Promise<void> } | undefined;
  // Each learns whether the server took its choice; false when a later one replaced it.
  const waiting: { resolve: (saved: boolean) => void; reject: (error: unknown) => void }[] = [];

  // A page being left runs nothing later, so what is still wanted goes now.
  const leaving = () => {
    if (wanted === known || wanted === sending || (left && left.rating === wanted)) return;
    left = { rating: wanted, request: putRating(outfitId, wanted) };
    left.request.catch(() => {});
  };

  const run = async () => {
    window.addEventListener('pagehide', leaving);
    while (waiting.length) {
      const rating = wanted;
      const asked = waiting.splice(0);
      const early = left;
      left = undefined;
      let saved = false;
      if (rating !== known) {
        sending = rating;
        try {
          await (early && early.rating === rating ? early.request : putRating(outfitId, rating));
          known = rating;
          saved = true;
        } catch (error) {
          // A newer choice is still to be tried; otherwise this failure is the answer.
          if (wanted === rating) [...asked.splice(0), ...waiting.splice(0)].forEach((ask) => ask.reject(error));
        }
        sending = undefined;
      }
      asked.forEach((ask) => ask.resolve(saved));
    }
    window.removeEventListener('pagehide', leaving);
    savers.delete(outfitId);
  };

  return (rating: number | null) => new Promise<boolean>((resolve, reject) => {
    wanted = rating;
    waiting.push({ resolve, reject });
    if (waiting.length === 1 && sending === undefined) void run();
  });
}

const savers = new Map<string, ReturnType<typeof createSaver>>();

export function useRateHistoryOutfit(outfitId: string) {
  const client = useQueryClient();

  return useMutation({
    mutationKey: ratingKey(outfitId),
    meta: { toastsOwnErrors: true },
    mutationFn: (rating: number | null) => {
      const save = savers.get(outfitId) ?? createSaver(outfitId);
      savers.set(outfitId, save);
      return save(rating);
    },
    onSuccess: async (saved) => {
      // A replaced choice settles at once, so that the stars never show it.
      if (!saved) return;
      await Promise.all([
        invalidateOutfitCaches(client),
        client.invalidateQueries({ queryKey: queryKeys.everyOutfit }),
      ]);
    },
  });
}

function isWashItem(item: unknown): item is WashItem {
  return !!item && typeof item === 'object' && 'id' in item && typeof item.id === 'string'
    && 'name' in item && (item.name === null || typeof item.name === 'string');
}

export function useUndoHistoryWear(wearId: string, outfitId: string) {
  const client = useQueryClient();

  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: async (washedItemIds?: string[]) => {
      try {
        return await api.post<{ learning_stale: boolean }>(
          `/wears/${wearId}/undo`,
          { washed_item_ids: washedItemIds },
        );
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          const detail = (error.data as { detail?: { error_code?: string; items?: unknown } } | null)?.detail;
          if (detail?.error_code === 'WASH_SINCE_WEAR' && Array.isArray(detail.items)
              && detail.items.length && detail.items.every(isWashItem)) {
            return { washedItems: detail.items };
          }
        }
        throw error;
      }
    },
    onSuccess: (result) => {
      if ('washedItems' in result) return;
      client.setQueryData<HistoryRow[]>(
        queryKeys.outfitWearHistory,
        (rows) => rows?.filter(({ wear }) => wear.id !== wearId),
      );
      invalidateOutfitCaches(client, outfitId);
      invalidateEveryItemWearCache(client);
      void client.invalidateQueries({ queryKey: queryKeys.everyOutfit });
      void client.invalidateQueries({ queryKey: queryKeys.learning.all });
      void client.invalidateQueries({ queryKey: queryKeys.washHistory('').slice(0, 1) });
    },
  });
}
