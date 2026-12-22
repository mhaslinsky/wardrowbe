import type { QueryClient } from '@tanstack/react-query';
import { queryKeys } from '@/lib/hooks/query-keys';

export function invalidateItemCaches(queryClient: QueryClient, itemId: string) {
  queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
  queryClient.invalidateQueries({ queryKey: queryKeys.item(itemId) });
}

export function invalidateItemWearCaches(queryClient: QueryClient, itemId: string) {
  invalidateItemCaches(queryClient, itemId);
  queryClient.invalidateQueries({ queryKey: queryKeys.wearStats.item(itemId) });
  queryClient.invalidateQueries({ queryKey: queryKeys.wearHistory.item(itemId) });
}

// Wearing an outfit bumps the wear count of every item in it, and the client does not always
// hold those ids (feedback only names the outfit), so every item and wear cache goes stale.
export function invalidateEveryItemWearCache(queryClient: QueryClient) {
  queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
  queryClient.invalidateQueries({ queryKey: queryKeys.everyItem });
  queryClient.invalidateQueries({ queryKey: queryKeys.wearStats.all });
  queryClient.invalidateQueries({ queryKey: queryKeys.wearHistory.all });
}

// Everything that draws an outfit: what it holds, how its pieces look and whether they need a
// wash. Any change to an item, a photo, a wear, a rating or an outfit goes through here.
export function invalidateOutfitViews(queryClient: QueryClient) {
  queryClient.invalidateQueries({ queryKey: queryKeys.outfits.all });
  const historyRefresh = queryClient.invalidateQueries({ queryKey: queryKeys.outfitWearHistory });
  queryClient.invalidateQueries({ queryKey: queryKeys.everyOutfit });
  queryClient.invalidateQueries({ queryKey: queryKeys.daySuggestions.all });
  queryClient.invalidateQueries({ queryKey: queryKeys.pendingOutfits.all });
  queryClient.invalidateQueries({ queryKey: queryKeys.pairings.all });
  return historyRefresh;
}

// Every payload that embeds an item photo URL goes stale when a photo changes, because
// a rotate writes new file names.
export function invalidateItemPhotoViews(queryClient: QueryClient) {
  invalidateOutfitViews(queryClient);
  queryClient.invalidateQueries({ queryKey: queryKeys.familyOutfits.all });
  queryClient.invalidateQueries({ queryKey: queryKeys.learning.all });
  queryClient.invalidateQueries({ queryKey: queryKeys.analytics.all });
  queryClient.invalidateQueries({ queryKey: queryKeys.wearHistory.all });
}

export function invalidatePrimaryImageQueries(queryClient: QueryClient, itemId: string) {
  invalidateItemCaches(queryClient, itemId);
  invalidateItemPhotoViews(queryClient);
}

export function invalidateOutfitCaches(queryClient: QueryClient, outfitId?: string) {
  queryClient.invalidateQueries({ queryKey: queryKeys.outfits.all });
  const historyRefresh = queryClient.invalidateQueries({ queryKey: queryKeys.outfitWearHistory });
  queryClient.invalidateQueries({ queryKey: queryKeys.daySuggestions.all });
  if (outfitId !== undefined) {
    queryClient.invalidateQueries({ queryKey: queryKeys.outfit(outfitId) });
  }
  queryClient.invalidateQueries({ queryKey: queryKeys.pendingOutfits.all });
  queryClient.invalidateQueries({ queryKey: queryKeys.analytics.all });
  queryClient.invalidateQueries({ queryKey: queryKeys.pairings.all });
  return historyRefresh;
}
