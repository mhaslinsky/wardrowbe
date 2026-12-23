'use client';

import { useEffect, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import type { ItemListFilter } from '@/lib/hooks/use-items';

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

/** What the closet shows. The address carries it, so a refresh or a shared link keeps it. */
export function useClosetView() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const [search, setSearch] = useState(() => searchParams.get('search') ?? '');
  const [group, setGroup] = useState(() => {
    const raw = searchParams.get('group');
    return GROUPS.find((name) => name === raw) ?? 'all';
  });
  const [type, setType] = useState(() => searchParams.get('type') ?? 'all');
  const [sortIndex, setSortIndex] = useState(
    () => sortIndexFrom(searchParams.get('sort')) ?? sortIndexFrom(remembered(SORT_KEY)) ?? MOST_WORN,
  );
  const [needsWash, setNeedsWash] = useState(() => searchParams.get('needsWash') === 'true');
  const [favorite, setFavorite] = useState(() => searchParams.get('favorite') === 'true');
  const [archived, setArchived] = useState(() => searchParams.get('archived') === 'true');
  const [across, setAcross] = useState<2 | 3>(() => (remembered(ACROSS_KEY) === '3' ? 3 : 2));

  useEffect(() => {
    const params = new URLSearchParams(searchParams.toString());
    const set = (key: string, value: string | false) => (value ? params.set(key, value) : params.delete(key));
    set('search', search);
    set('group', group !== 'all' && group);
    set('type', type !== 'all' && type);
    // A linked default stays in the address, or the remembered order would replace it on return.
    set('sort', (sortIndex !== MOST_WORN || searchParams.has('sort')) && String(sortIndex));
    set('needsWash', needsWash && 'true');
    set('favorite', favorite && 'true');
    set('archived', archived && 'true');
    const next = params.toString();
    if (next !== searchParams.toString()) {
      router.replace(next ? `/dashboard/wardrobe?${next}` : '/dashboard/wardrobe', { scroll: false });
    }
  }, [search, group, type, sortIndex, needsWash, favorite, archived, searchParams, router]);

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
    setSearch,
    group,
    chooseGroup: (next: string) => {
      setGroup(next as typeof group);
      setType('all');
    },
    type,
    chooseType: (next: string) => {
      setType(next);
      setGroup('all');
    },
    sortIndex,
    chooseSort: (next: number) => {
      setSortIndex(next);
      remember(SORT_KEY, next);
    },
    needsWash,
    setNeedsWash,
    favorite,
    setFavorite,
    archived,
    setArchived,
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
    clear: () => {
      setSearch('');
      setGroup('all');
      setType('all');
      setNeedsWash(false);
      setFavorite(false);
      setArchived(false);
    },
    key: JSON.stringify([search, group, type, needsWash, favorite, archived, sortIndex]),
  };
}

export type ClosetView = ReturnType<typeof useClosetView>;
