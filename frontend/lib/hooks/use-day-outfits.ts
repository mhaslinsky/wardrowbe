import { useState } from 'react';
import { useUserProfile, useUserToday } from '@/lib/hooks/use-user';
import type { SuggestRequest } from '@/lib/types';
import { useMutation, useMutationState, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { api, ApiError } from '@/lib/api';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { invalidateEveryItemWearCache, invalidateOutfitCaches, invalidateOutfitViews } from '@/lib/hooks/cache-invalidation';
import type { WearReply } from '@/lib/hooks/use-logged-wear';
import { ratingSaves } from './use-history';
import { queryKeys } from '@/lib/hooks/query-keys';

interface DaySuggestion {
  id: string;
  outfit_id: string;
  status: string;
  origin: 'scheduled' | 'on_demand' | 'pairing' | 'external' | 'inspiration' | 'manual';
  occasion: string | null;
  suggested_for: string;
  proposed_items: { item_id: string; layer_type: string | null; position: number }[];
}

// What GET /suggestions adds with with_outfits.
export interface SuggestionCard extends DaySuggestion {
  outfit: Outfit;
  outfit_rating: number | null;
}

/** The card of one suggestion: its own pieces and text, with the outfit's rating. */
export function cardOutfit({ outfit, outfit_rating }: SuggestionCard): Outfit & { rating: number | null } {
  return { ...outfit, feedback: null, rating: outfit_rating };
}

/** A suggestion as the day's screens list it. */
export const asDayLook = (row: SuggestionCard) => ({
  suggestionId: row.id,
  origin: row.origin,
  isPlan: isOpenPlan(row),
  outfit: cardOutfit(row),
  /** With any that were deleted since, which `outfit` leaves out. */
  proposed: row.proposed_items,
});

/** A plan for a day that is still open. Build can leave several on one day; the newest counts. A deleted pairing leaves manual rows too. */
export const isOpenPlan = ({ origin, occasion, status }: Pick<DaySuggestion, 'origin' | 'occasion' | 'status'>) =>
  origin === 'manual' && occasion !== 'pairing' && (status === 'suggested' || status === 'viewed');

interface SuggestionWear extends WearReply {
  outfit_id: string;
}

export function useDaySuggestions(date: string, enabled: boolean) {
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: queryKeys.daySuggestions.forDate(date),
    enabled,
    queryFn: async ({ signal }) => {
      const suggestions = await api.get<SuggestionCard[]>('/suggestions', { params: { date, with_outfits: 'true' }, signal });
      return suggestions.filter(({ status }) => status === 'suggested' || status === 'viewed')
        .map(asDayLook);
    },
  });
}

export function useDismissDaySuggestion() {
  useSetTokenIfAvailable();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ suggestionId, action, comment }: { suggestionId: string; action: 'not-today' | 'never'; comment?: string }) => {
      // A rating arriving after Never would clear it.
      const saving = action === 'never' ? ratingSaves() : null;
      if (saving) await saving;
      const path = `/suggestions/${suggestionId}/${action}`;
      return comment ? api.post<DaySuggestion>(path, { comment }) : api.post<DaySuggestion>(path);
    },
    onSettled: (_data, _error, { action }) => {
      invalidateOutfitViews(queryClient);
      queryClient.invalidateQueries({ queryKey: queryKeys.learning.all });
      // Never empties trip days and reworks the packing list.
      if (action === 'never') queryClient.invalidateQueries({ queryKey: queryKeys.trips.all });
    },
  });
}

/** Reads the days again. A first read still running is dropped, as the new one would join it and show the old plan. */
async function readDaysAgain(queryClient: QueryClient) {
  await queryClient.cancelQueries({ queryKey: queryKeys.daySuggestions.all });
  invalidateOutfitViews(queryClient);
}

/** Puts an outfit on a day ahead, in place of what was planned for it. */
export function usePlanOutfit() {
  useSetTokenIfAvailable();
  const queryClient = useQueryClient();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: ({ outfitId, date, suggestionId }: { outfitId: string; date: string; suggestionId?: string }) =>
      api.post<DaySuggestion>('/suggestions/plan', { outfit_id: outfitId, date, suggestion_id: suggestionId }),
    onSettled: () => readDaysAgain(queryClient),
  });
}

/** Takes every plan off a day, as the one under the newest would otherwise take its place. */
export function useRemovePlans() {
  useSetTokenIfAvailable();
  const queryClient = useQueryClient();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: async (date: string) => {
      const rows = await api.get<DaySuggestion[]>('/suggestions', { params: { date_from: date, date_to: date } });
      // Oldest first, so that the plan on screen stays until the others are gone.
      for (const { id } of rows.filter(isOpenPlan)) await api.post<DaySuggestion>(`/suggestions/${id}/skip`);
    },
    onSettled: () => readDaysAgain(queryClient),
  });
}

export function useLogDayWear() {
  useSetTokenIfAvailable();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ outfitId, date, itemIds, suggestionId }: { outfitId: string; date: string; itemIds?: string[]; suggestionId?: string }) =>
      suggestionId
        ? api.post<SuggestionWear>(`/suggestions/${suggestionId}/wear`, itemIds ? { item_ids: itemIds } : undefined)
        : api.post<Outfit & WearReply>(`/outfits/${outfitId}/wore`, { date, ...(itemIds ? { item_ids: itemIds } : {}) }),
    onSuccess: (outfit, { outfitId }) => {
      invalidateOutfitCaches(queryClient, outfitId);
      queryClient.invalidateQueries({ queryKey: queryKeys.outfit('outfit_id' in outfit ? outfit.outfit_id : outfit.id) });
      queryClient.invalidateQueries({ queryKey: queryKeys.learning.all });
      invalidateEveryItemWearCache(queryClient);
    },
  });
}

export type WashedItem = { id: string; name: string | null; washed_at: string };

function washedItems(error: unknown): WashedItem[] | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  const detail = (error.data as { detail?: { error_code?: string; items?: unknown } } | null)?.detail;
  if (detail?.error_code !== 'WASH_SINCE_WEAR' || !Array.isArray(detail.items) || !detail.items.length) return null;
  return detail.items.every((item) => item && typeof item.id === 'string' && (item.name === null || typeof item.name === 'string') && typeof item.washed_at === 'string')
    ? detail.items : null;
}

const UNDO_WEAR = ['undo-wear'];

/** Whether this wear is being undone, or has been: true before the wears are read again. */
export function useWearUndone(wearId: string) {
  const undos = useMutationState({
    filters: { mutationKey: UNDO_WEAR },
    select: ({ state: { status, variables, data } }) => (variables as { wearId: string } | undefined)?.wearId === wearId
      && (status === 'pending' || (status === 'success' && !('washedItems' in (data as object)))),
  });
  return undos.includes(true);
}

export function useUndoDayWear() {
  useSetTokenIfAvailable();
  const queryClient = useQueryClient();
  return useMutation({
    mutationKey: UNDO_WEAR,
    mutationFn: async ({ wearId, washedItemIds }: { outfitId: string; wearId: string; washedItemIds?: string[] }) => {
      try {
        return await api.post<Outfit & { learning_stale: boolean }>(
          `/wears/${wearId}/undo`,
          washedItemIds !== undefined ? { washed_item_ids: washedItemIds } : {},
        );
      } catch (error) {
        const items = washedItems(error);
        if (items) return { washedItems: items };
        throw error;
      }
    },
    onSuccess: (result, { outfitId }) => {
      if ('washedItems' in result) return;
      invalidateOutfitCaches(queryClient, outfitId);
      queryClient.invalidateQueries({ queryKey: queryKeys.learning.all });
      invalidateEveryItemWearCache(queryClient);
      queryClient.invalidateQueries({ queryKey: queryKeys.washHistory('').slice(0, 1) });
    },
  });
}

export async function loggedOutfitName(error: unknown): Promise<string | null> {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  const detail = (error.data as { detail?: { error_code?: string; existing_ids?: string[] } })?.detail;
  if (detail?.error_code !== 'DAY_LOGGED' || !detail.existing_ids?.[0]) return null;
  const outfit = await api.get<Outfit>(`/outfits/${detail.existing_ids[0]}`);
  return outfit.name || outfit.occasion;
}

export function useDaySelection() {
  const { data: profile } = useUserProfile();
  const today = useUserToday()();
  const [selectedDate, setDate] = useState<string | null>(null);
  return { date: selectedDate ?? today, today, setDate, ready: !!profile };
}

export function useGenerateDayOptions({ toastsOwnErrors = false } = {}) {
  useSetTokenIfAvailable();
  const queryClient = useQueryClient();
  return useMutation({
    meta: { toastsOwnErrors },
    mutationFn: (request: SuggestRequest & { date: string }) =>
      api.post<Outfit[]>('/outfits/suggest-options', request),
    onSuccess: () => invalidateOutfitCaches(queryClient),
  });
}
