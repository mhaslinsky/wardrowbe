import { type Mutation, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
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

// Queued choices a running save has already delivered.
const delivered = new WeakSet<Mutation<unknown, Error, unknown, unknown>>();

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

export function useRateHistoryOutfit(outfitId: string) {
  const client = useQueryClient();

  return useMutation({
    mutationKey: ratingKey(outfitId),
    // Saves for one outfit run in the order chosen, from whichever page they were made.
    scope: { id: `rate-${outfitId}` },
    meta: { toastsOwnErrors: true },
    mutationFn: async (rating: number | null) => {
      const newest = () => client.getMutationCache().findAll({ mutationKey: ratingKey(outfitId) }).at(-1);
      const first = newest();
      // A queued choice that a different one has replaced, or that was already sent, is not sent.
      if (first && (first.state.variables !== rating || delivered.has(first))) return;

      let sent = rating;
      // A queued save does not start in a hidden tab, so the running one sends what came after it.
      const sendNewest = () => {
        const next = newest();
        if (!next || next.state.variables === sent) return;
        sent = next.state.variables as number | null;
        return putRating(outfitId, sent).then(() => { delivered.add(next); });
      };
      const leaving = () => { sendNewest()?.catch(() => {}); };
      window.addEventListener('pagehide', leaving);
      try {
        await putRating(outfitId, rating);
        for (let next = sendNewest(); next; next = sendNewest()) await next;
      } finally {
        window.removeEventListener('pagehide', leaving);
      }
    },
    onSuccess: async () => {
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
