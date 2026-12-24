import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import type { SuggestionCard } from '@/lib/hooks/use-day-outfits';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE } from '@/lib/pagination';

export interface WearEntry {
  wear_id: string;
  local_date: string;
  // The suggestion this wear answered, and the one it was swapped from.
  suggestion_id?: string | null;
  swapped_suggestion_id?: string | null;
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

/** Whether a wear of its day names this suggestion; old data only marks the row worn. */
export function isWornSuggestion(suggestion: CalendarSuggestion, wears: WearEntry[]) {
  return suggestion.status === 'worn' || wears.some((wear) =>
    wear.local_date === suggestion.suggested_for
    && (wear.suggestion_id === suggestion.id || wear.swapped_suggestion_id === suggestion.id));
}

function useSuggestionRange<Row>(from: string, to: string, enabled: boolean, cards: boolean) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: cards ? queryKeys.daySuggestions.cards(from, to) : queryKeys.daySuggestions.range(from, to),
    enabled: enabled && status !== 'loading',
    queryFn: ({ signal }) =>
      api.get<Row[]>('/suggestions', {
        signal,
        params: { date_from: from, date_to: to, ...(cards ? { with_outfits: 'true' } : {}) },
      }),
  });
}

/** Every suggestion of the days, answered or not. */
export function useSuggestionsBetween(from: string, to: string, enabled = true) {
  return useSuggestionRange<CalendarSuggestion>(from, to, enabled, false);
}

/** The suggestions of one day, or of the days up to another, each with the card it shows. */
export function useSuggestionCards(date: string, enabled: boolean, to = date) {
  return useSuggestionRange<SuggestionCard>(date, to, enabled, true);
}
