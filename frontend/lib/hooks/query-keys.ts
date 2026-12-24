import type { ItemFilter } from '@/lib/types';
import type { OutfitFilters } from '@/lib/hooks/use-outfits';
import type { PairingFilters } from '@/lib/hooks/use-pairings';

// Invariant: the optimistic updaters call setQueriesData on queryKeys.items.all and
// queryKeys.outfits.all and assume every cache entry under those prefixes is a list response
// (for outfits, either one page or the infinite list's pages),
// so a single-item or single-outfit key must never be nested under ['items'] or ['outfits'].
const ITEMS = ['items'] as const;
const OUTFITS = ['outfits'] as const;
const DAY_SUGGESTIONS = ['day-suggestions'] as const;
const PENDING_OUTFITS = ['pendingOutfits'] as const;
const FAMILY_OUTFITS = ['familyOutfits'] as const;
const ANALYTICS = ['analytics'] as const;
const LEARNING = ['learning'] as const;
const PAIRINGS = ['pairings'] as const;
const ITEM = ['item'] as const;
const WEAR_STATS = ['wear-stats'] as const;
const WEAR_HISTORY = ['wear-history'] as const;

export const queryKeys = {
  considering: {
    all: ['considering'] as const,
    list: (email: string | null | undefined, state: 'considering' | 'passed') => ['considering', email, state] as const,
    entry: (email: string | null | undefined, id: string) => ['considering', email, 'entry', id] as const,
    evidence: (email: string | null | undefined, id: string) => ['considering', email, 'evidence', id] as const,
  },
  trips: {
    all: ['trips'] as const,
    list: (email: string | null | undefined) => ['trips', email] as const,
  },
  inspiration: ['inspiration'] as const,
  authConfig: ['auth-config'] as const,
  authUser: ['auth-user'] as const,
  userProfile: ['user-profile'] as const,
  previewPhoto: ['preview-photo'] as const,
  outfitPreviews: ['outfit-preview'] as const,
  outfitPreview: (outfitId: string) => ['outfit-preview', outfitId] as const,
  drawOutfitPreview: (outfitId: string) => ['draw-outfit-preview', outfitId] as const,
  features: ['features'] as const,
  weather: ['weather'] as const,
  preferences: ['preferences'] as const,
  family: ['family'] as const,
  daySuggestions: {
    all: DAY_SUGGESTIONS,
    forDate: (date: string) => [...DAY_SUGGESTIONS, date] as const,
    range: (from: string, to: string) => [...DAY_SUGGESTIONS, 'range', from, to] as const,
    cards: (from: string, to: string) => [...DAY_SUGGESTIONS, 'cards', from, to] as const,
  },

  items: {
    all: ITEMS,
    list: (filters: ItemFilter, page: number, pageSize: number) =>
      [...ITEMS, filters, page, pageSize] as const,
  },
  item: (itemId: string) => [...ITEM, itemId] as const,
  everyItem: ITEM,
  itemTypes: ['item-types'] as const,
  colorDistribution: ['color-distribution'] as const,
  taggingProgress: ['tagging-progress'] as const,
  washHistory: (itemId: string) => ['wash-history', itemId] as const,
  garmentDetection: (itemId: string) => ['garment-detection', itemId] as const,
  wearStats: {
    all: WEAR_STATS,
    item: (itemId: string) => [...WEAR_STATS, itemId] as const,
  },
  wearHistory: {
    all: WEAR_HISTORY,
    item: (itemId: string) => [...WEAR_HISTORY, itemId] as const,
    list: (itemId: string, limit: number) => [...WEAR_HISTORY, itemId, limit] as const,
  },

  outfitWearHistory: ['outfit-wear-history'] as const,
  // Nested under the wear history key so whatever refreshes History refreshes these too.
  wears: {
    range: (from: string, to: string) => ['outfit-wear-history', 'wears', from, to] as const,
    before: (date: string) => ['outfit-wear-history', 'wears', 'before', date] as const,
  },
  outfits: {
    all: OUTFITS,
    list: (filters: OutfitFilters, page: number, pageSize: number) =>
      [...OUTFITS, filters, page, pageSize] as const,
    infinite: (filters: OutfitFilters, pageSize: number) =>
      [...OUTFITS, 'infinite', filters, pageSize] as const,
    records: (filters: OutfitFilters & { view: string }, pageSize: number) =>
      [...OUTFITS, 'records', filters, pageSize] as const,
  },
  outfitName: (owner: string, locale: string, itemIds: string) => ['outfit-name', owner, locale, itemIds] as const,
  everyOutfit: ['outfit'] as const,
  outfit: (outfitId: string) => ['outfit', outfitId] as const,
  regroupSource: (token: string, outfitId: string) => ['regroup-source', token, outfitId] as const,
  // Nested under the outfit key so every outfit invalidation refreshes the record too.
  outfitRecord: (outfitId: string) => ['outfit', outfitId, 'record'] as const,
  pendingOutfits: {
    all: PENDING_OUTFITS,
    list: (limit: number) => [...PENDING_OUTFITS, limit] as const,
  },
  familyOutfits: {
    all: FAMILY_OUTFITS,
    list: (memberId: string | undefined, page: number, pageSize: number) =>
      [...FAMILY_OUTFITS, memberId, page, pageSize] as const,
    wearsAll: [...FAMILY_OUTFITS, 'wears'] as const,
    wears: (memberId: string | undefined, page: number, pageSize: number) =>
      [...FAMILY_OUTFITS, 'wears', memberId, page, pageSize] as const,
  },
  familyRatings: (outfitId: string) => ['familyRatings', outfitId] as const,

  analytics: {
    all: ANALYTICS,
    summary: (days: number) => [...ANALYTICS, days] as const,
  },
  learning: {
    all: LEARNING,
    itemPairs: (itemId: string, limit: number) =>
      [...LEARNING, 'item-pairs', itemId, limit] as const,
  },
  pairings: {
    all: PAIRINGS,
    list: (pageSize: number, filters: PairingFilters) =>
      [...PAIRINGS, 'list', pageSize, filters] as const,
    forItem: (itemId: string) => [...PAIRINGS, 'item', itemId] as const,
    forItemPage: (itemId: string, page: number, pageSize: number) =>
      [...PAIRINGS, 'item', itemId, page, pageSize] as const,
  },

  notificationSettings: ['notification-settings'] as const,
  ntfyDefaults: ['ntfy-defaults'] as const,
  schedules: ['schedules'] as const,
  notificationHistory: (limit: number) => ['notification-history', limit] as const,
};
