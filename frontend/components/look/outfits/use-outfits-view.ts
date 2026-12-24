'use client';

import { useState } from 'react';
import { useAddressQuery } from '@/components/look/use-address-query';
import type { OutfitRecordFilters } from '@/lib/hooks/use-outfits';
import { PAIRINGS_ENABLED } from '@/lib/feature-switches';

export const OUTFITS_PATH = '/dashboard/outfits';
export const WORDS = ['all', 'ready', 'to-rate', 'my-looks', 'worn'] as const;
export type Word = (typeof WORDS)[number];
/** What Filter narrows by, on top of the word. */
const narrows = (): Narrow[] => ['ready', 'replacements', 'ai', ...(PAIRINGS_ENABLED ? (['pairings'] as const) : [])];
// Divides by two, three and five, so that a full page ends on a full row.
export const OUTFITS_PAGE_SIZE = 30;
// The server refuses a longer search.
export const SEARCH_LENGTH = 50;
export type Narrow = 'ready' | 'replacements' | 'ai' | 'pairings';

const ACROSS_KEY = 'outfits-across';

// Older links name these as the list itself; they are filters now.
function upToDate(query: string): string {
  const params = new URLSearchParams(query);
  const filter = params.get('filter');
  if (filter === null || (WORDS as readonly string[]).includes(filter)) return query;
  params.delete('filter');
  if ((narrows() as string[]).includes(filter)) params.set(filter, 'true');
  return params.toString();
}

export function rememberedAcross(): 2 | 3 {
  try {
    return window.localStorage.getItem(ACROSS_KEY) === '3' ? 3 : 2;
  } catch {
    return 2;
  }
}

/** What the Outfits page shows. The address carries it, so Back and a refresh keep it. */
export function useOutfitsView() {
  const [query, change] = useAddressQuery(OUTFITS_PATH, upToDate);
  const params = new URLSearchParams(query);
  const word: Word = WORDS.find((one) => one === params.get('filter')) ?? 'all';
  const search = params.get('search') ?? '';
  const offered = narrows().filter((name) => !(name === 'ready' && word === 'ready'));
  const narrowed = offered.filter(
    (name) => params.get(name) === 'true',
  );
  const has = (name: Narrow) => narrowed.includes(name);
  const [across, setAcross] = useState<2 | 3>(rememberedAcross);
  const set = (values: Record<string, string | false>) =>
    change((next) => {
      for (const [key, value] of Object.entries(values)) {
        if (value) next.set(key, value);
        else next.delete(key);
      }
    });

  const fromSuggestions = has('replacements') || has('ai') || has('pairings');

  /** The list's query, but for the search words. */
  const filters: OutfitRecordFilters = {
    view:
      word === 'to-rate'
        ? 'to-rate'
        : word === 'my-looks' || word === 'worn' || fromSuggestions
          ? 'all'
          : 'collection',
    ...(word === 'my-looks' && { is_lookbook: true }),
    ...(word === 'worn' && { worn: true }),
    ...((word === 'ready' || has('ready')) && { ready_to_wear: true }),
    ...(has('replacements') && { is_replacement: true }),
    ...(has('ai') && { source: 'scheduled,on_demand' }),
    ...(has('pairings') && { is_pairing: true }),
  };

  return {
    word,
    chooseWord: (next: string) => set({ filter: next !== 'all' && next }),
    search,
    setSearch: (next: string) => set({ search: next.slice(0, SEARCH_LENGTH) }),
    offered,
    narrowed,
    toggle: (name: Narrow) => set({ [name]: !has(name) && 'true' }),
    filters,
    filterCount: narrowed.length,
    clearable: Boolean(search) || narrowed.length > 0,
    clear: () => set({ search: false, ready: false, replacements: false, ai: false, pairings: false }),
    /** Selecting to delete is offered everywhere but the plain list of everything. */
    canSelect: word === 'to-rate' || word === 'my-looks' || word === 'worn' || fromSuggestions,
    across,
    toggleAcross: () => {
      const next = across === 2 ? 3 : 2;
      setAcross(next);
      try {
        window.localStorage.setItem(ACROSS_KEY, String(next));
      } catch {
        return;
      }
    },
    key: JSON.stringify([word, search, narrowed]),
  };
}

export type OutfitsView = ReturnType<typeof useOutfitsView>;
