'use client';

import { useState } from 'react';
import type { ItemListFilter } from '@/lib/hooks/use-items';
import { useAddressQuery } from './use-address-query';

export const SORT_OPTIONS = [
  { value: 'created_at', order: 'desc', message: 'newestFirst' },
  { value: 'created_at', order: 'asc', message: 'oldestFirst' },
  { value: 'last_worn', order: 'desc', message: 'recentlyWorn' },
  { value: 'last_worn', order: 'asc', message: 'leastRecentlyWorn' },
  { value: 'wear_count', order: 'desc', message: 'mostWorn' },
  { value: 'wear_count', order: 'asc', message: 'leastWorn' },
  { value: 'name', order: 'asc', message: 'nameAZ' },
  { value: 'name', order: 'desc', message: 'nameZA' },
] as const;

const MOST_WORN = 4;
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
  const [query, change] = useAddressQuery(withOrder);
  const params = new URLSearchParams(query);
  const search = params.get('search') ?? '';
  const group = GROUPS.find((name) => name === params.get('group')) ?? 'all';
  const type = params.get('type') ?? 'all';
  const sortIndex = sortIndexFrom(params.get('sort')) ?? MOST_WORN;
  const needsWash = params.get('needsWash') === 'true';
  const favorite = params.get('favorite') === 'true';
  const archived = params.get('archived') === 'true';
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
    needs_wash: needsWash || undefined,
    favorite: favorite || undefined,
    is_archived: archived,
  };
  const filters: ItemListFilter = { ...selectionFilters, sort_by: sort.value, sort_order: sort.order };

  return {
    search,
    setSearch: (next: string) => set({ search: next }),
    group,
    chooseGroup: (next: string) => set({ group: next !== 'all' && next, type: false }),
    type,
    chooseType: (next: string) => set({ type: next !== 'all' && next, group: false }),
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
    filterCount: [needsWash, favorite, type !== 'all', archived].filter(Boolean).length,
    narrowed: Boolean(search) || group !== 'all' || type !== 'all' || needsWash || favorite,
    clear: () => set({ search: false, group: false, type: false, needsWash: false, favorite: false, archived: false }),
    key: JSON.stringify([search, group, type, needsWash, favorite, archived, sortIndex]),
  };
}

export type ClosetView = ReturnType<typeof useClosetView>;
