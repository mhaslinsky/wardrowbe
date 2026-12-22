import { useInfiniteQuery, useQueries, useQuery } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import { proposedPieces } from '@/lib/hooks/use-day-outfits';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE } from '@/lib/pagination';

export interface WearEntry {
  wear_id: string;
  local_date: string;
  outfit: Outfit;
}

interface WearPage {
  wears: WearEntry[];
  total: number;
  page: number;
  has_more: boolean;
}

export interface CalendarSuggestion {
  id: string;
  outfit_id: string;
  suggested_for: string;
  occasion: string | null;
  status: string;
  origin: string;
  proposed_items: { item_id: string; layer_type: string | null; position: number }[];
}

/** Every wear from one day to another, both included. */
export function useWearsBetween(from: string, to: string, enabled = true) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.wears.range(from, to),
    enabled: enabled && status !== 'loading',
    queryFn: async ({ signal }) => {
      const wears: WearEntry[] = [];
      for (let page = 1; ; page += 1) {
        const result = await api.get<WearPage>('/wears', {
          signal,
          params: { date_from: from, date_to: to, page: String(page), page_size: String(MAX_PAGE_SIZE) },
        });
        wears.push(...result.wears);
        if (!result.has_more) return wears;
        if (!result.wears.length) throw new Error('Incomplete wear page');
      }
    },
  });
}

export function useWearsBefore(date: string) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useInfiniteQuery({
    queryKey: queryKeys.wears.before(date),
    enabled: status !== 'loading',
    initialPageParam: 1,
    queryFn: ({ pageParam, signal }) =>
      api.get<WearPage>('/wears', {
        signal,
        params: { before: date, page: String(pageParam), page_size: String(DEFAULT_PAGE_SIZE) },
      }),
    getNextPageParam: (last) => (last.has_more ? last.page + 1 : undefined),
  });
}

/** One card per suggestion, each with the pieces it proposed, even when two share an outfit. */
export function useSuggestedOutfits(suggestions: CalendarSuggestion[]) {
  const queries = useQueries({
    queries: suggestions.map((suggestion) => ({
      // Under the day suggestions key, so a change to any outfit refreshes the card.
      queryKey: queryKeys.daySuggestions.card(suggestion.id),
      queryFn: async ({ signal }: { signal: AbortSignal }) => {
        const outfit = await api.get<Outfit>(`/outfits/${suggestion.outfit_id}`, { signal });
        const items = suggestion.proposed_items.length
          ? await proposedPieces(outfit, suggestion.proposed_items, signal)
          : outfit.items;
        return { ...outfit, items };
      },
    })),
  });
  return {
    cards: queries.flatMap((query, index) => (query.data ? [{ id: suggestions[index].id, outfit: query.data }] : [])),
    isLoading: queries.some((query) => query.isLoading),
    isError: queries.some((query) => query.isError),
  };
}

/** Whether a wear already shows this suggestion: its outfit, worn with the pieces it proposed. */
export function isWornSuggestion(suggestion: CalendarSuggestion, wears: WearEntry[]) {
  const proposed = suggestion.proposed_items.map((piece) => piece.item_id);
  return wears.some(({ outfit }) =>
    outfit.id === suggestion.outfit_id
    && (!proposed.length
      || (proposed.length === outfit.items.length && outfit.items.every((item) => proposed.includes(item.id)))));
}

/** Every suggestion of the days, answered or not. */
export function useSuggestionsBetween(from: string, to: string, enabled = true) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.daySuggestions.range(from, to),
    enabled: enabled && status !== 'loading',
    queryFn: ({ signal }) =>
      api.get<CalendarSuggestion[]>('/suggestions', { signal, params: { date_from: from, date_to: to } }),
  });
}
