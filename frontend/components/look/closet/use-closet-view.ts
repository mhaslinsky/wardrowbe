'use client';

import { useState } from 'react';
import type { ItemListFilter } from '@/lib/hooks/use-items';
import { CHART_COLORS } from './color-moods';
import { useAddressQuery } from '@/components/look/use-address-query';

export const SORT_OPTIONS = [
  { value: 'created_at', order: 'desc', message: 'newestFirst' },
  { value: 'created_at', order: 'asc', message: 'oldestFirst' },
  { value: 'last_worn', order: 'desc', message: 'recentlyWorn' },
  { value: 'last_worn', order: 'asc', message: 'leastRecentlyWorn' },
  { value: 'group_wear', order: 'desc', message: 'mostWorn' },
  { value: 'wear_count', order: 'asc', message: 'leastWorn' },
  { value: 'name', order: 'asc', message: 'nameAZ' },
  { value: 'name', order: 'desc', message: 'nameZA' },
] as const;

const MOST_WORN = 4;
/** Most worn, least worn and newest; the other orders sit under More. */
export const MAIN_SORTS: readonly number[] = [MOST_WORN, 5, 0];
export const SEASONS = ['spring', 'summer', 'fall', 'winter'] as const;
type Season = (typeof SEASONS)[number];
const SORT_KEY = 'closet-sort';
const ACROSS_KEY = 'closet-across';

export const GROUPS = ['layers', 'tops', 'bottoms', 'shoes', 'extras'] as const;

function sortIndexFrom(raw: string | null): number | null {
  if (raw === null || raw === '') return null;
  const index = Number(raw);
  return Number.isInteger(index) && index >= 0 && index < SORT_OPTIONS.length ? index : null;
}

// Storage can be unavailable (private browsing); the choice then lasts for this visit only.
function remembered(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function remember(key: string, value: number) {
  try {
    window.localStorage.setItem(key, String(value));
  } catch {
    return;
  }
}

// Every history entry names its order, or a later choice would change what Back returns to.
function withOrder(query: string): string {
  const params = new URLSearchParams(query);
  if (sortIndexFrom(params.get('sort')) === null) {
    params.set('sort', String(sortIndexFrom(remembered(SORT_KEY)) ?? MOST_WORN));
  }
  return params.toString();
}

/** What the closet shows. The address carries it, so Back, a refresh or a shared link keeps it. */
export function useClosetView() {
  const [query, change] = useAddressQuery('/dashboard/wardrobe', withOrder);
  const params = new URLSearchParams(query);
  const search = params.get('search') ?? '';
  const group = GROUPS.find((name) => name === params.get('group')) ?? 'all';
  const type = params.get('type') ?? 'all';
  const sortIndex = sortIndexFrom(params.get('sort')) ?? MOST_WORN;
  const needsWash = params.get('needsWash') === 'true';
  const favorite = params.get('favorite') === 'true';
  const archived = params.get('archived') === 'true';
  const named = params.get('colors')?.split(',') ?? [];
  const colors: string[] = CHART_COLORS.map((color) => color.value).filter((color) => named.includes(color));
  const season = SEASONS.find((name) => name === params.get('season')) ?? null;
  const setColors = (next: string[]) => set({ colors: next.join(',') });
  const [across, setAcross] = useState<2 | 3>(() => (remembered(ACROSS_KEY) === '3' ? 3 : 2));
  const set = (values: Record<string, string | false>) =>
    change((next) => {
      for (const [key, value] of Object.entries(values)) {
        if (value) next.set(key, value);
        else next.delete(key);
      }
    });

  const sort = SORT_OPTIONS[sortIndex];
  // The server takes the same selection filters for bulk actions as for the list.
  const selectionFilters = {
    type: type !== 'all' ? type : undefined,
    group: group !== 'all' ? group : undefined,
    search: search || undefined,
    colors: colors.length ? colors : undefined,
    seasons: season ? [season] : undefined,
    needs_wash: needsWash || undefined,
    favorite: favorite || undefined,
    is_archived: archived,
  };
  const filters: ItemListFilter = { ...selectionFilters, sort_by: sort.value, sort_order: sort.order };

  return {
    search,
    forgetItem: () => set({ item: false }),
    setSearch: (next: string) => set({ search: next }),
    group,
    chooseGroup: (next: string) => set({ group: next !== 'all' && next, type: false }),
    type,
    chooseType: (next: string) => set({ type: next !== 'all' && next, group: false }),
    colors,
    setColors,
    toggleColor: (color: string) =>
      setColors(colors.includes(color) ? colors.filter((one) => one !== color) : [...colors, color]),
    season,
    setSeason: (next: Season | null) => set({ season: next ?? false }),
    sortIndex,
    chooseSort: (next: number) => {
      remember(SORT_KEY, next);
      set({ sort: String(next) });
    },
    needsWash,
    setNeedsWash: (next: boolean) => set({ needsWash: next && 'true' }),
    favorite,
    setFavorite: (next: boolean) => set({ favorite: next && 'true' }),
    archived,
    setArchived: (next: boolean) => set({ archived: next && 'true' }),
    across,
    toggleAcross: () => {
      const next = across === 2 ? 3 : 2;
      setAcross(next);
      remember(ACROSS_KEY, next);
    },
    filters,
    selectionFilters,
    filterCount: [colors.length > 0, season, needsWash, favorite, type !== 'all', archived].filter(Boolean).length,
    narrowed: Boolean(search || colors.length || season) || group !== 'all' || type !== 'all' || needsWash || favorite,
    clear: () =>
      set({ search: false, group: false, type: false, colors: false, season: false, needsWash: false, favorite: false, archived: false }),
    key: JSON.stringify([search, group, type, colors, season, needsWash, favorite, archived, sortIndex]),
  };
}

export type ClosetView = ReturnType<typeof useClosetView>;
