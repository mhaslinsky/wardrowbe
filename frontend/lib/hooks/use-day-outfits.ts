import { useState } from 'react';
import { useUserProfile, useUserToday } from '@/lib/hooks/use-user';
import type { Item, OutfitItem, SuggestRequest } from '@/lib/types';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, ApiError } from '@/lib/api';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { invalidateEveryItemWearCache, invalidateOutfitCaches, invalidateOutfitViews } from '@/lib/hooks/cache-invalidation';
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

interface SuggestionWear {
  outfit_id: string;
}

/** The pieces a suggestion proposed, which can differ from its outfit's in what rides along. */
export async function proposedPieces(
  outfit: Outfit,
  proposed: DaySuggestion['proposed_items'],
  signal?: AbortSignal,
): Promise<OutfitItem[]> {
  const ordered = [...proposed].sort((first, second) => first.position - second.position);
  const items = await Promise.all(ordered.map(async ({ item_id, layer_type, position }): Promise<OutfitItem | null> => {
    const item = outfit.items.find(({ id }) => id === item_id);
    if (item) return { ...item, layer_type, position };
    try {
      const found = await api.get<Item>(`/items/${item_id}`, { signal });
      return {
        id: found.id, type: found.type, subtype: found.subtype ?? null, name: found.name ?? null,
        primary_color: found.primary_color ?? null, colors: found.colors, needs_wash: found.needs_wash,
        image_path: found.image_path, thumbnail_path: found.thumbnail_path ?? null, image_url: found.image_url ?? null,
        thumbnail_url: found.thumbnail_url ?? null, medium_url: found.medium_url, layer_type, position,
      };
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return null;
      throw error;
    }
  }));
  return items.filter((item): item is OutfitItem => item !== null);
}

export function useDaySuggestions(date: string, enabled: boolean) {
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: queryKeys.daySuggestions.forDate(date),
    enabled,
    queryFn: async ({ signal }) => {
      const suggestions = await api.get<DaySuggestion[]>('/suggestions', { params: { date }, signal });
      return Promise.all(suggestions.filter(({ status }) => status === 'suggested' || status === 'viewed')
        .map(async (suggestion) => {
          const [outfit, record] = await Promise.all([
            api.get<Outfit>(`/outfits/${suggestion.outfit_id}`, { signal }),
            api.get<{ rating: number | null }>(`/outfit-records/${suggestion.outfit_id}`, { signal }).catch((error) => {
              if (error instanceof ApiError && error.status === 404) return null;
              throw error;
            }),
          ]);
          const items = await proposedPieces(outfit, suggestion.proposed_items, signal);
          return {
            suggestionId: suggestion.id,
            outfit: {
              ...outfit, occasion: suggestion.occasion ?? outfit.occasion, scheduled_for: suggestion.suggested_for,
              feedback: null, rating: record ? record.rating : outfit.feedback?.rating ?? null, items,
            },
          };
        }));
    },
  });
}

export function useDismissDaySuggestion() {
  useSetTokenIfAvailable();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ suggestionId, action, comment }: { suggestionId: string; action: 'not-today' | 'never'; comment?: string }) => {
      const path = `/suggestions/${suggestionId}/${action}`;
      return comment ? api.post<DaySuggestion>(path, { comment }) : api.post<DaySuggestion>(path);
    },
    onSettled: () => {
      invalidateOutfitViews(queryClient);
      queryClient.invalidateQueries({ queryKey: queryKeys.learning.all });
    },
  });
}

export function useLogDayWear() {
  useSetTokenIfAvailable();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ outfitId, date, itemIds, suggestionId }: { outfitId: string; date: string; itemIds?: string[]; suggestionId?: string }) =>
      suggestionId
        ? api.post<SuggestionWear>(`/suggestions/${suggestionId}/wear`, itemIds ? { item_ids: itemIds } : undefined)
        : api.post<Outfit>(`/outfits/${outfitId}/wore`, { date, ...(itemIds ? { item_ids: itemIds } : {}) }),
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

export function useUndoDayWear() {
  useSetTokenIfAvailable();
  const queryClient = useQueryClient();
  return useMutation({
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

export function useGenerateDayOptions() {
  useSetTokenIfAvailable();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (request: SuggestRequest & { date: string }) =>
      api.post<Outfit[]>('/outfits/suggest-options', request),
    onSuccess: () => invalidateOutfitCaches(queryClient),
  });
}
