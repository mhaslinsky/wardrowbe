'use client';

import { useEffect, useRef, useState } from 'react';
import { redrawPhotos, type RedrawSelection } from '@/lib/photo-redraw';
import { useQueries, useQuery, useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api, API_BASE_PATH, getAccessToken, ApiError, NetworkError } from '@/lib/api';
import { useSetTokenIfAvailable, applySessionToken } from '@/lib/hooks/use-session-token';
import {
  Item,
  ItemListResponse,
  ItemFilter,
  WashHistoryEntry,
  ItemImage,
  RemoveBackgroundQueuedResponse,
  TaggingProgress,
} from '@/lib/types';
import { applyItemEdits, type ItemEdits } from '@/lib/tag-edits';
import { chunkArray } from '@/lib/utils';
import { enqueueFiles } from '@/lib/upload-queue';
import { startDrain } from '@/lib/upload-manager';
import { queryKeys } from '@/lib/hooks/query-keys';
import {
  invalidateItemCaches,
  invalidateItemWearCaches,
  invalidateItemPhotoViews,
  invalidateOutfitViews,
  invalidatePrimaryImageQueries,
} from '@/lib/hooks/cache-invalidation';
import { processingPollInterval } from '@/lib/hooks/query-timing';
import { DEFAULT_PAGE_SIZE } from '@/lib/pagination';
import { fetchBulkUploadLimit } from '@/lib/hooks/use-features';

// Capped at the server's max_bulk_upload_count from /health/features, because a
// chunk over that limit fails as a whole with a 400.
const BULK_UPLOAD_CHUNK_SIZE = 20;

export type ItemListFilter = ItemFilter & { group?: string };

function itemListQuery(filters: ItemListFilter, page: number, pageSize: number) {
  return {
    queryKey: queryKeys.items.list(filters, page, pageSize),
    queryFn: async () => {
      const params: Record<string, string> = {
        page: String(page),
        page_size: String(pageSize),
      };
      if (filters.type) params.type = filters.type;
      if (filters.group) params.group = filters.group;
      if (filters.watches) params.watches = 'true';
      if (filters.colors?.length) params.colors = filters.colors.join(',');
      if (filters.seasons?.length) params.seasons = filters.seasons.join(',');
      if (filters.search) params.search = filters.search;
      if (filters.favorite !== undefined) params.favorite = String(filters.favorite);
      if (filters.needs_wash !== undefined) params.needs_wash = String(filters.needs_wash);
      if (filters.is_archived !== undefined) params.is_archived = String(filters.is_archived);
      if (filters.sort_by) params.sort_by = filters.sort_by;
      if (filters.sort_order) params.sort_order = filters.sort_order;
      if (filters.ids) params.ids = filters.ids;

      return api.get<ItemListResponse>('/items', { params });
    },
    refetchInterval: (query: { state: { data: ItemListResponse | undefined } }) =>
      processingPollInterval(!!query.state.data?.items?.some((item) => item.status === 'processing')),
    // Tagging runs server-side in the worker, so it keeps going while the tab is
    // hidden. Without this the polling stops and the UI looks frozen, which reads
    // as "analysis stopped when I switched tabs".
    refetchIntervalInBackground: true,
  };
}

export function useItems(filters: ItemListFilter = {}, page = 1, pageSize = DEFAULT_PAGE_SIZE) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    ...itemListQuery(filters, page, pageSize),
    enabled: status !== 'loading',
  });
}

// Each page stays its own queryKeys.items.list entry, so the optimistic list updaters keep
// working and a cached page shows at once instead of being copied into component state.
export function useItemPages(
  filters: ItemListFilter,
  pageCount: number,
  pageSize = DEFAULT_PAGE_SIZE,
  // The pages are refreshed together, and only while a piece in them is being analyzed.
  { together = false }: { together?: boolean } = {},
) {
  const queryClient = useQueryClient();
  const { status } = useSession();
  useSetTokenIfAvailable();

  const list = useQueries({
    queries: Array.from({ length: pageCount }, (_, index) => ({
      ...itemListQuery(filters, index + 1, pageSize),
      enabled: status !== 'loading',
      ...(together && { refetchInterval: false as const }),
    })),
    combine: (results) => {
      const seen = new Set<string>();
      const items: Item[] = [];
      let repeated = false;
      for (const result of results) {
        for (const item of result.data?.items ?? []) {
          repeated ||= seen.has(item.id);
          if (seen.has(item.id)) continue;
          seen.add(item.id);
          items.push(item);
        }
      }
      const loaded = results.filter((result) => result.data);
      return {
        items,
        repeated,
        firstTotal: results[0]?.data?.total,
        total: results[0]?.data?.total ?? 0,
        hasMore: loaded[loaded.length - 1]?.data?.has_more ?? false,
        loadedPages: loaded.length,
        lastPageEmpty: loaded[loaded.length - 1]?.data?.items?.length === 0,
        isLoading: status === 'loading' || (results[0]?.isLoading ?? false),
        isFetching: results.some((result) => result.isFetching),
        isError: results.some((result) => result.isError),
      };
    },
  });

  const processing = together && list.items.some((item) => item.status === 'processing');
  useEffect(() => {
    if (!processing) return;
    const timer = setInterval(
      () => queryClient.invalidateQueries({ queryKey: queryKeys.items.all }),
      processingPollInterval(true),
    );
    return () => clearInterval(timer);
  }, [processing, queryClient]);

  // A piece added or removed shifts every later page, so a page kept from before misses or repeats one.
  const view = JSON.stringify([filters, pageSize]);
  const last = useRef({ view, total: list.firstTotal, repeated: list.repeated });
  useEffect(() => {
    const before = last.current;
    last.current = { view, total: list.firstTotal, repeated: list.repeated };
    if (!together || before.view !== view || before.total === undefined || pageCount < 2) return;
    // An optimistic edit changes the total before the server has; its own refresh follows.
    if (queryClient.isMutating()) return;
    if (before.total !== list.firstTotal || (list.repeated && !before.repeated)) {
      void queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
    }
  }, [together, view, list.firstTotal, list.repeated, pageCount, queryClient]);

  return list;
}

export function usePhotoJobRefresh(items: Item[] | undefined) {
  const queryClient = useQueryClient();
  const runningPhotoJobs = useRef(new Set<string>());

  useEffect(() => {
    if (!items) return;
    const finished = items.some(
      (item) => item.status !== 'processing' && runningPhotoJobs.current.has(item.id)
    );
    runningPhotoJobs.current = new Set(
      items.filter((item) => item.status === 'processing' && item.processing_kind).map((item) => item.id)
    );
    if (finished) invalidateItemPhotoViews(queryClient);
  }, [items, queryClient]);
}

export function useTaggingProgress() {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.taggingProgress,
    queryFn: () => api.get<TaggingProgress>('/items/tagging-progress'),
    enabled: status !== 'loading',
    refetchInterval: (query) => {
      const data = query.state.data as TaggingProgress | undefined;
      return processingPollInterval(!!data && data.processing > 0);
    },
    refetchIntervalInBackground: true,
  });
}

export function useItem(itemId: string) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.item(itemId),
    queryFn: () => api.get<Item>(`/items/${itemId}`),
    enabled: !!itemId && status !== 'loading',
    refetchInterval: (query) =>
      processingPollInterval(
        query.state.data?.status === 'processing' ||
          query.state.data?.photo_redraw?.status === 'generating'
      ),
  });
}

export function useCreateItem() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (formData: FormData) => {
      const token = session?.accessToken || getAccessToken();
      const headers: Record<string, string> = {};
      if (token) {
        headers['Authorization'] = `Bearer ${token}`;
      }

      let response: Response;
      try {
        // Use the Next.js proxy path for client-side requests
        response = await fetch(`${API_BASE_PATH}/items`, {
          method: 'POST',
          body: formData,
          credentials: 'include',
          headers,
        });
      } catch {
        if (!navigator.onLine) {
          throw new NetworkError('You appear to be offline. Please check your connection.');
        }
        throw new NetworkError('Unable to connect to server. Please try again.');
      }

      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new ApiError(
          data.detail || 'Failed to create item',
          response.status,
          data
        );
      }

      return response.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
    },
  });
}

export function useUpdateItem() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: async ({ id, data }: { id: string; data: ItemEdits }) => {
      applySessionToken(session);
      // The counts say what a type change did to the outfits.
      return api.patch<Item & { outfits_combined?: number; outfits_split?: number }>(`/items/${id}`, data);
    },
    onMutate: async ({ id, data }) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.items.all });
      await queryClient.cancelQueries({ queryKey: queryKeys.item(id) });

      const previousListData = queryClient.getQueriesData({ queryKey: queryKeys.items.all });
      const previousItemData = queryClient.getQueryData<Item>(queryKeys.item(id));

      queryClient.setQueriesData({ queryKey: queryKeys.items.all }, (old: ItemListResponse | undefined) => {
        if (!old) return old;
        return {
          ...old,
          items: old.items.map((item) => (item.id === id ? applyItemEdits(item, data) : item)),
        };
      });

      if (previousItemData) {
        queryClient.setQueryData<Item>(queryKeys.item(id), applyItemEdits(previousItemData, data));
      }

      return { previousListData, previousItemData };
    },
    onError: (_err, variables, context) => {
      if (context?.previousListData) {
        context.previousListData.forEach(([queryKey, data]) => {
          queryClient.setQueryData(queryKey, data);
        });
      }
      if (context?.previousItemData) {
        queryClient.setQueryData(queryKeys.item(variables.id), context.previousItemData);
      }
    },
    onSuccess: (updatedItem, variables) => {
      // Use the server's authoritative copy (server-derived fields like updated_at)
      // rather than the optimistic merge, since the response is already in hand.
      queryClient.setQueryData(queryKeys.item(variables.id), updatedItem);
      queryClient.setQueriesData({ queryKey: queryKeys.items.all }, (old: ItemListResponse | undefined) => {
        if (!old) return old;
        return {
          ...old,
          items: old.items.map((item) => (item.id === variables.id ? updatedItem : item)),
        };
      });
    },
    onSettled: (_data, _error, variables) => {
      invalidateItemCaches(queryClient, variables.id);
      invalidateOutfitViews(queryClient);
      // Rules show a piece's name, and one for a type follows a change of type.
      queryClient.invalidateQueries({ queryKey: queryKeys.itemRules.all });
    },
  });
}

export function useRemoveBackground() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async ({ id, bg_color }: { id: string; bg_color?: string }) => {
      applySessionToken(session);
      return api.post<RemoveBackgroundQueuedResponse>(`/items/${id}/remove-background`, {
        bg_color,
      });
    },
    // The photo only changes when the image worker finishes; the caller refreshes image queries then.
    onSuccess: (_, { id }) => {
      const markQueued = (item: Item): Item =>
        item.id === id
          ? { ...item, status: 'processing', processing_kind: 'background_removal' }
          : item;
      queryClient.setQueriesData({ queryKey: queryKeys.items.all }, (old: ItemListResponse | undefined) =>
        old?.items ? { ...old, items: old.items.map(markQueued) } : old
      );
      queryClient.setQueryData<Item>(queryKeys.item(id), (old) => old && markQueued(old));
      queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
    },
  });
}

export function useRestoreOriginal() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (id: string) => {
      applySessionToken(session);
      return api.post<Item>(`/items/${id}/restore-original`);
    },
    onSuccess: (_, id) => {
      invalidatePrimaryImageQueries(queryClient, id);
    },
  });
}

export function useReplaceItemImage() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async ({ itemId, file }: { itemId: string; file: File }) => {
      const token = session?.accessToken || getAccessToken();
      const formData = new FormData();
      formData.append('image', file);

      const headers: Record<string, string> = {};
      if (token) {
        headers['Authorization'] = `Bearer ${token}`;
      }

      const response = await fetch(`${API_BASE_PATH}/items/${itemId}/image`, {
        method: 'PUT',
        body: formData,
        credentials: 'include',
        headers,
      });

      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new ApiError(data.detail || 'Failed to replace image', response.status, data);
      }

      return response.json() as Promise<Item>;
    },
    onSuccess: (_, variables) => {
      invalidatePrimaryImageQueries(queryClient, variables.itemId);
    },
  });
}

export function useDeleteItem() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: async (id: string) => {
      applySessionToken(session);
      return api.delete(`/items/${id}`);
    },
    onMutate: async (deletedId) => {
      // Cancel outgoing refetches
      await queryClient.cancelQueries({ queryKey: queryKeys.items.all });

      // Snapshot previous value
      const previousData = queryClient.getQueriesData({ queryKey: queryKeys.items.all });

      // Optimistically remove from all item queries
      queryClient.setQueriesData({ queryKey: queryKeys.items.all }, (old: ItemListResponse | undefined) => {
        if (!old) return old;
        return {
          ...old,
          items: old.items.filter((item) => item.id !== deletedId),
          total: old.total - 1,
        };
      });

      return { previousData };
    },
    onError: (_err, _id, context) => {
      // Rollback on error
      if (context?.previousData) {
        context.previousData.forEach(([queryKey, data]) => {
          queryClient.setQueryData(queryKey, data);
        });
      }
    },
    onSettled: () => {
      // Refetch to ensure consistency
      queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.itemTypes });
      invalidateItemPhotoViews(queryClient);
    },
  });
}

export function useArchiveItem() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: async ({ id, reason }: { id: string; reason?: string }) => {
      applySessionToken(session);
      return api.post<Item>(`/items/${id}/archive`, { reason });
    },
    onSuccess: (_, { id }) => invalidateArchiveViews(queryClient, [id]),
  });
}

export function useRestoreItem() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: async (id: string) => {
      applySessionToken(session);
      return api.post<Item>(`/items/${id}/restore`);
    },
    onSuccess: (_, id) => invalidateArchiveViews(queryClient, [id]),
  });
}

const ARCHIVE_REQUESTS_AT_ONCE = 4;

// There is no bulk archive route, so this sends one request per item.
export function useArchiveItems() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (ids: string[]) => {
      applySessionToken(session);
      let next = 0;
      const archivedIds: string[] = [];
      const failedIds: string[] = [];
      const worker = async () => {
        while (next < ids.length) {
          const id = ids[next++];
          try {
            await api.post(`/items/${id}/archive`, {});
            archivedIds.push(id);
          } catch {
            failedIds.push(id);
          }
        }
      };
      await Promise.all(Array.from({ length: ARCHIVE_REQUESTS_AT_ONCE }, worker));
      return { archivedIds, failedIds };
    },
    onSettled: (_data, _error, ids) => invalidateArchiveViews(queryClient, ids),
  });
}

export function invalidateArchiveViews(queryClient: QueryClient, ids: string[]) {
  ids.forEach((id) => queryClient.invalidateQueries({ queryKey: queryKeys.item(id) }));
  queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
  queryClient.invalidateQueries({ queryKey: queryKeys.itemTypes });
  invalidateItemPhotoViews(queryClient);
}

export function useLogWear() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async ({
      id,
      worn_at,
      occasion,
    }: {
      id: string;
      worn_at?: string;
      occasion?: string;
    }) => {
      applySessionToken(session);
      return api.post<Item>(`/items/${id}/wear`, { worn_at, occasion });
    },
    onSuccess: (_, variables) => {
      invalidateItemWearCaches(queryClient, variables.id);
      invalidateOutfitViews(queryClient);
    },
  });
}

export function usePutInWash() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (id: string) => {
      applySessionToken(session);
      return api.post<Item>(`/items/${id}/in-the-wash`);
    },
    onSuccess: (_, id) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.item(id) });
      invalidateOutfitViews(queryClient);
    },
  });
}

export function useLogWash() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async ({
      id,
      washed_at,
      method,
      notes,
    }: {
      id: string;
      washed_at?: string;
      method?: string;
      notes?: string;
    }) => {
      applySessionToken(session);
      return api.post<Item>(`/items/${id}/wash`, { washed_at, method, notes });
    },
    onSuccess: (_, variables) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.item(variables.id) });
      queryClient.invalidateQueries({ queryKey: queryKeys.washHistory(variables.id) });
      invalidateOutfitViews(queryClient);
    },
  });
}

export function useWashHistory(itemId: string) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.washHistory(itemId),
    queryFn: () => api.get<WashHistoryEntry[]>(`/items/${itemId}/wash-history`),
    enabled: !!itemId && status !== 'loading',
  });
}

export interface WearStats {
  total_wears: number;
  days_since_last_worn: number | null;
  average_wears_per_month: number;
  wear_by_month: Record<string, number>;
  wear_by_day_of_week: Record<string, number>;
  most_common_occasion: string | null;
}

export function useItemWearStats(itemId: string) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.wearStats.item(itemId),
    queryFn: () => api.get<WearStats>(`/items/${itemId}/wear-stats`),
    enabled: !!itemId && status !== 'loading',
  });
}

export interface WearHistoryEntry {
  id: string;
  // Absent when the piece was logged on its own.
  wear_id?: string;
  worn_at: string;
  occasion?: string;
  notes?: string;
  outfit?: {
    id: string;
    occasion: string;
    items: Array<{
      id: string;
      type: string;
      name?: string;
      thumbnail_url?: string;
    }>;
  };
}

export function useItemWearHistory(itemId: string, limit = 10) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.wearHistory.list(itemId, limit),
    queryFn: () => api.get<WearHistoryEntry[]>(`/items/${itemId}/history?limit=${limit}`),
    enabled: !!itemId && status !== 'loading',
  });
}

export function useAddItemImage() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async ({ itemId, file }: { itemId: string; file: File }) => {
      const token = session?.accessToken || getAccessToken();
      const formData = new FormData();
      formData.append('image', file);

      const headers: Record<string, string> = {};
      if (token) {
        headers['Authorization'] = `Bearer ${token}`;
      }

      const response = await fetch(`${API_BASE_PATH}/items/${itemId}/images`, {
        method: 'POST',
        body: formData,
        credentials: 'include',
        headers,
      });

      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new ApiError(data.detail || 'Failed to upload image', response.status, data);
      }

      return response.json() as Promise<ItemImage>;
    },
    onSuccess: (_, variables) => {
      invalidateItemCaches(queryClient, variables.itemId);
    },
  });
}

export function useDeleteItemImage() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async ({ itemId, imageId }: { itemId: string; imageId: string }) => {
      applySessionToken(session);
      return api.delete(`/items/${itemId}/images/${imageId}`);
    },
    onSuccess: (_, variables) => {
      invalidatePrimaryImageQueries(queryClient, variables.itemId);
    },
  });
}

export function useSetPrimaryImage() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async ({ itemId, imageId }: { itemId: string; imageId: string }) => {
      applySessionToken(session);
      return api.post<Item>(`/items/${itemId}/images/${imageId}/set-primary`);
    },
    onSuccess: (_, variables) => {
      invalidatePrimaryImageQueries(queryClient, variables.itemId);
    },
  });
}

export function useRotateImage() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async ({
      id,
      direction,
    }: {
      id: string;
      direction: 'cw' | 'ccw';
    }) => {
      applySessionToken(session);
      return api.post<Item>(`/items/${id}/rotate?direction=${direction}`);
    },
    onSuccess: (item, variables) => {
      queryClient.setQueryData(queryKeys.item(variables.id), item);
      queryClient.setQueriesData<ItemListResponse>({ queryKey: queryKeys.items.all }, (previous) => {
        if (!previous) return previous;
        return { ...previous, items: previous.items.map((cached) => cached.id === item.id ? item : cached) };
      });
      invalidatePrimaryImageQueries(queryClient, variables.id);
    },
  });
}

export function useItemTypes() {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.itemTypes,
    queryFn: () => api.get<Array<{ type: string; count: number }>>('/items/types'),
    enabled: status !== 'loading',
  });
}

export function useColorDistribution() {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.colorDistribution,
    queryFn: () => api.get<Array<{ color: string; count: number }>>('/items/colors'),
    enabled: status !== 'loading',
  });
}

export function useReanalyzeItem() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    // A plain id keeps the AI's answers for anything already set; with replace, the AI redoes its
    // own earlier answers and only what a person edited is kept.
    mutationFn: async (target: string | { id: string; replace?: boolean }) => {
      const { id, replace } = typeof target === 'string' ? { id: target, replace: false } : target;
      applySessionToken(session);
      return api.post<{ job_id?: string; status: string; retry_after_seconds?: number }>(
        `/items/${id}/analyze${replace ? '?replace=true' : ''}`
      );
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
    },
  });
}

export function useCancelAnalysis() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (id: string) => {
      applySessionToken(session);
      return api.post<Item>(`/items/${id}/cancel-analysis`);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
    },
  });
}

export type BulkUploadErrorCode =
  | 'too_large'
  | 'unsupported_format'
  | 'duplicate'
  | 'invalid_image'
  | 'processing_failed';

export interface BulkUploadResult {
  filename: string;
  success: boolean;
  item?: Item;
  error?: string;
  error_code?: BulkUploadErrorCode | null;
  duplicate?: boolean;
  existing_item_id?: string;
}

export interface BulkUploadResponse {
  total: number;
  successful: number;
  failed: number;
  results: BulkUploadResult[];
}

export interface BulkDeleteResponse extends BulkBatchResponse {
  deleted: number;
  failed: number;
  deleted_ids: string[];
  archive_only: { id: string; reasons: string[] }[];
  // `failed` also counts the archive-only items; these are the real failures.
  failed_ids: string[];
  // Picked by hand but no longer in the view they were picked from, so left alone.
  skipped_ids: string[];
}

export interface BulkOperationParams {
  // Either provide explicit item_ids, or use select_all with excluded_ids
  item_ids?: string[];
  select_all?: boolean;
  excluded_ids?: string[];
  // Delete only: with select_all, refuse if another number matches.
  expected_count?: number;
  // Filters to apply when using select_all (to match the current view)
  filters?: {
    type?: string;
    group?: string;
    colors?: string[];
    seasons?: string[];
    search?: string;
    needs_wash?: boolean;
    favorite?: boolean;
    is_archived?: boolean;
  };
}

interface BulkBatchResponse {
  errors: string[];
  next_cursor?: string | null;
  has_more?: boolean;
}

// The server caps how many items one bulk request touches. An explicit id list
// is ours to keep under the cap, but a select_all is only filters here, so the
// server walks it and hands back a cursor for the next batch.
const MAX_BULK_BATCHES = 200;

function mergeBulkBatches<T extends BulkBatchResponse>(
  acc: T,
  batch: T,
  sumKeys: (keyof T)[]
): T {
  const merged = { ...acc, ...batch } as T;
  for (const key of sumKeys) {
    merged[key] = ((acc[key] as number) + (batch[key] as number)) as T[keyof T];
  }
  for (const key of Object.keys(batch) as (keyof T)[]) {
    const [before, after] = [acc[key], batch[key]];
    if (Array.isArray(before) && Array.isArray(after)) {
      merged[key] = [...before, ...after] as T[keyof T];
    }
  }
  return merged;
}

const BULK_ACTION_LIMIT_ERROR = /^Maximum (\d+) items per bulk action$/;

// The server's max_bulk_action_count is admin-tunable on a self-hosted install
// and is not exposed to the client, so it is learned from the first rejection
// and cached, the same way the upload queue learns max_bulk_upload_count.
let learnedBulkActionLimit: number | null = null;

function bulkActionLimitFrom(error: unknown): number | null {
  if (!(error instanceof ApiError) || error.status !== 400) return null;
  const match = error.message.match(BULK_ACTION_LIMIT_ERROR);
  return match ? Number(match[1]) : null;
}

type PartlyDone = Error & { deletedBefore?: number };

// What a delete's earlier batches removed travels with the error that stopped it.
function addDeleted(error: unknown, count: number) {
  if (count && error instanceof Error) (error as PartlyDone).deletedBefore = deletedBefore(error) + count;
}

export function deletedBefore(error: unknown): number {
  return error instanceof Error ? (error as PartlyDone).deletedBefore ?? 0 : 0;
}

const deletedBy = (batch: BulkBatchResponse) => (batch as BulkBatchResponse & { deleted?: number }).deleted ?? 0;

async function drainIdList<T extends BulkBatchResponse>(
  path: string,
  params: BulkOperationParams,
  ids: string[],
  sumKeys: (keyof T)[]
): Promise<T> {
  const chunks = learnedBulkActionLimit ? chunkArray(ids, learnedBulkActionLimit) : [ids];
  const results: T[] = [];

  for (const chunk of chunks) {
    try {
      results.push(await api.post<T>(path, { ...params, item_ids: chunk }));
    } catch (error) {
      const limit = bulkActionLimitFrom(error);
      try {
        if (limit === null || limit >= chunk.length) throw error;
        learnedBulkActionLimit = limit;
        results.push(await drainIdList<T>(path, params, chunk, sumKeys));
      } catch (stopped) {
        addDeleted(stopped, results.reduce((sum, result) => sum + deletedBy(result), 0));
        throw stopped;
      }
    }
  }

  return results.reduce((acc, result) => mergeBulkBatches(acc, result, sumKeys));
}

async function drainCursor<T extends BulkBatchResponse>(
  path: string,
  params: BulkOperationParams,
  sumKeys: (keyof T)[]
): Promise<T> {
  let batch = await api.post<T>(path, params);
  let merged = batch;

  let left = params.expected_count;

  for (let i = 0; batch.has_more && batch.next_cursor && i < MAX_BULK_BATCHES; i++) {
    if (left !== undefined) {
      const done = batch as unknown as BulkDeleteResponse;
      left -= done.deleted + done.failed;
    }
    try {
      batch = await api.post<T>(path, {
        ...params,
        after_id: batch.next_cursor,
        ...(left !== undefined && { expected_count: left }),
      });
    } catch (error) {
      addDeleted(error, deletedBy(merged));
      throw error;
    }
    merged = mergeBulkBatches(merged, batch, sumKeys);
  }

  return merged;
}

export async function drainBulkAction<T extends BulkBatchResponse>(
  path: string,
  params: BulkOperationParams,
  sumKeys: (keyof T)[]
): Promise<T> {
  if (params.item_ids?.length) {
    return drainIdList<T>(path, params, params.item_ids, sumKeys);
  }
  return drainCursor<T>(path, params, sumKeys);
}

export function useBulkDeleteItems() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: async (params: BulkOperationParams) => {
      applySessionToken(session);
      return drainBulkAction<BulkDeleteResponse>('/items/bulk/delete', params, [
        'deleted',
        'failed',
      ]);
    },
    onMutate: async (params) => {
      // Cancel outgoing refetches
      await queryClient.cancelQueries({ queryKey: queryKeys.items.all });

      // Snapshot previous value
      const previousData = queryClient.getQueriesData({ queryKey: queryKeys.items.all });

      // Optimistically update UI
      if (params.select_all) {
        // If select_all, remove all items except excluded ones
        const excludedSet = new Set(params.excluded_ids || []);
        queryClient.setQueriesData({ queryKey: queryKeys.items.all }, (old: ItemListResponse | undefined) => {
          if (!old) return old;
          return {
            ...old,
            items: old.items.filter((item) => excludedSet.has(item.id)),
            total: excludedSet.size,
          };
        });
      } else if (params.item_ids) {
        // Remove specific items
        const deletedSet = new Set(params.item_ids);
        queryClient.setQueriesData({ queryKey: queryKeys.items.all }, (old: ItemListResponse | undefined) => {
          if (!old) return old;
          return {
            ...old,
            items: old.items.filter((item) => !deletedSet.has(item.id)),
            total: old.total - params.item_ids!.length,
          };
        });
      }

      return { previousData };
    },
    onError: (_err, _params, context) => {
      // Rollback on error
      if (context?.previousData) {
        context.previousData.forEach(([queryKey, data]) => {
          queryClient.setQueryData(queryKey, data);
        });
      }
    },
    onSettled: () => {
      // Refetch to ensure consistency
      queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.itemTypes });
      invalidateItemPhotoViews(queryClient);
    },
  });
}

export interface BulkAnalyzeResponse extends BulkBatchResponse {
  queued: number;
  failed: number;
  skipped: number;
  cooldown: number;
  retry_after_seconds: number | null;
}

export function useBulkReanalyzeItems() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (params: BulkOperationParams) => {
      applySessionToken(session);
      const result = await drainBulkAction<BulkAnalyzeResponse>('/items/bulk/analyze', params, [
        'queued',
        'failed',
        'skipped',
        'cooldown',
      ]);
      // retry_after_seconds is a wait, not a tally: summing batches would tell
      // the user to wait far longer than any single item actually needs.
      return result;
    },
    onMutate: async (params) => {
      // Cancel outgoing refetches
      await queryClient.cancelQueries({ queryKey: queryKeys.items.all });

      // Snapshot previous value
      const previousData = queryClient.getQueriesData({ queryKey: queryKeys.items.all });

      // Optimistically set items to processing status
      if (params.select_all) {
        const excludedSet = new Set(params.excluded_ids || []);
        queryClient.setQueriesData({ queryKey: queryKeys.items.all }, (old: ItemListResponse | undefined) => {
          if (!old) return old;
          return {
            ...old,
            items: old.items.map((item) =>
              !excludedSet.has(item.id)
                ? { ...item, status: 'processing' as const, ai_started_at: null }
                : item
            ),
          };
        });
      } else if (params.item_ids) {
        const itemIdSet = new Set(params.item_ids);
        queryClient.setQueriesData({ queryKey: queryKeys.items.all }, (old: ItemListResponse | undefined) => {
          if (!old) return old;
          return {
            ...old,
            items: old.items.map((item) =>
              itemIdSet.has(item.id)
                ? { ...item, status: 'processing' as const, ai_started_at: null }
                : item
            ),
          };
        });
      }

      return { previousData };
    },
    onError: (_err, _params, context) => {
      // Rollback on error
      if (context?.previousData) {
        context.previousData.forEach(([queryKey, data]) => {
          queryClient.setQueryData(queryKey, data);
        });
      }
    },
    onSettled: () => {
      // Refetch to ensure consistency
      queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
    },
  });
}

export interface BulkCancelAnalysisResponse extends BulkBatchResponse {
  cancelled: number;
  skipped: number;
}

export function useBulkCancelAnalysis() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (params: BulkOperationParams) => {
      applySessionToken(session);
      return drainBulkAction<BulkCancelAnalysisResponse>(
        '/items/bulk/cancel-analysis',
        params,
        ['cancelled', 'skipped']
      );
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.taggingProgress });
    },
  });
}

export interface BulkRotateResponse extends BulkBatchResponse {
  queued: number;
  failed: number;
  skipped: number;
}

export function useBulkRotateItems() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (params: BulkOperationParams & { direction: 'cw' | 'ccw' }) => {
      applySessionToken(session);
      return drainBulkAction<BulkRotateResponse>('/items/bulk/rotate', params, [
        'queued',
        'failed',
        'skipped',
      ]);
    },
    onMutate: async (params) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.items.all });
      const previousData = queryClient.getQueriesData({ queryKey: queryKeys.items.all });

      const shouldMark = params.select_all
        ? (id: string) => !new Set(params.excluded_ids || []).has(id)
        : (id: string) => new Set(params.item_ids || []).has(id);

      queryClient.setQueriesData({ queryKey: queryKeys.items.all }, (old: ItemListResponse | undefined) => {
        if (!old) return old;
        return {
          ...old,
          items: old.items.map((item) =>
            shouldMark(item.id)
              ? {
                  ...item,
                  status: 'processing' as const,
                  processing_kind: 'rotate' as const,
                  ai_started_at: null,
                }
              : item
          ),
        };
      });

      return { previousData };
    },
    onError: (_err, _params, context) => {
      if (context?.previousData) {
        context.previousData.forEach(([queryKey, data]) => {
          queryClient.setQueryData(queryKey, data);
        });
      }
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
    },
  });
}

export interface BulkRemoveBackgroundResponse extends BulkBatchResponse {
  queued: number;
  failed: number;
  skipped: number;
  already_done: number;
}

export function useBulkRemoveBackgroundItems() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (params: BulkOperationParams & { bg_color?: string }) => {
      applySessionToken(session);
      return drainBulkAction<BulkRemoveBackgroundResponse>(
        '/items/bulk/remove-background',
        params,
        ['queued', 'failed', 'skipped', 'already_done']
      );
    },
    onMutate: async (params) => {
      // Cancel outgoing refetches
      await queryClient.cancelQueries({ queryKey: queryKeys.items.all });

      // Snapshot previous value
      const previousData = queryClient.getQueriesData({ queryKey: queryKeys.items.all });

      // Optimistically set items to processing status, mirroring useBulkReanalyzeItems
      if (params.select_all) {
        const excludedSet = new Set(params.excluded_ids || []);
        queryClient.setQueriesData({ queryKey: queryKeys.items.all }, (old: ItemListResponse | undefined) => {
          if (!old) return old;
          return {
            ...old,
            items: old.items.map((item) =>
              !excludedSet.has(item.id)
                ? {
                    ...item,
                    status: 'processing' as const,
                    processing_kind: 'background_removal' as const,
                  }
                : item
            ),
          };
        });
      } else if (params.item_ids) {
        const itemIdSet = new Set(params.item_ids);
        queryClient.setQueriesData({ queryKey: queryKeys.items.all }, (old: ItemListResponse | undefined) => {
          if (!old) return old;
          return {
            ...old,
            items: old.items.map((item) =>
              itemIdSet.has(item.id)
                ? {
                    ...item,
                    status: 'processing' as const,
                    processing_kind: 'background_removal' as const,
                  }
                : item
            ),
          };
        });
      }

      return { previousData };
    },
    onError: (_err, _params, context) => {
      // Rollback on error
      if (context?.previousData) {
        context.previousData.forEach(([queryKey, data]) => {
          queryClient.setQueryData(queryKey, data);
        });
      }
    },
    onSettled: () => {
      // Refetch to ensure consistency
      queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
    },
  });
}

function uploadBulkItemsChunk(
  files: File[],
  skipAi: boolean,
  token: string | null | undefined,
  onProgress: (percent: number) => void
): Promise<BulkUploadResponse> {
  const formData = new FormData();
  files.forEach((file) => {
    formData.append('images', file);
  });
  formData.append('skip_ai', String(skipAi));

  return new Promise<BulkUploadResponse>((resolve, reject) => {
    const xhr = new XMLHttpRequest();

    xhr.upload.addEventListener('progress', (event) => {
      if (event.lengthComputable) {
        onProgress(Math.round((event.loaded / event.total) * 100));
      }
    });

    xhr.addEventListener('load', () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          const response = JSON.parse(xhr.responseText) as BulkUploadResponse;
          resolve(response);
        } catch {
          reject(new ApiError('Invalid response from server', xhr.status, {}));
        }
      } else {
        let errorMessage = 'Failed to upload items';
        try {
          const errorData = JSON.parse(xhr.responseText);
          errorMessage = errorData.detail || errorMessage;
          reject(new ApiError(errorMessage, xhr.status, errorData));
        } catch {
          reject(new ApiError(errorMessage, xhr.status, {}));
        }
      }
    });

    xhr.addEventListener('error', () => {
      if (!navigator.onLine) {
        reject(new NetworkError('You appear to be offline. Please check your connection.'));
      } else {
        reject(new NetworkError('Unable to connect to server. Please try again.'));
      }
    });

    xhr.addEventListener('abort', () => {
      reject(new NetworkError('Upload was cancelled.'));
    });

    xhr.open('POST', `${API_BASE_PATH}/items/bulk`);
    xhr.withCredentials = true;
    if (token) {
      xhr.setRequestHeader('Authorization', `Bearer ${token}`);
    }
    xhr.send(formData);
  });
}

// The backend's wording is matched verbatim; it is the fallback when
// /health/features does not report the limit.
const BULK_LIMIT_ERROR = /^Maximum (\d+) images per bulk upload$/;

export function bulkUploadLimitFromDetail(detail: unknown): number | null {
  if (typeof detail !== 'string') return null;
  const match = detail.match(BULK_LIMIT_ERROR);
  return match ? Number(match[1]) : null;
}

// Same server-side cap upload-manager.ts's durable path works around: a
// chunk sized for the default 20 gets the whole request rejected (not just
// the excess files) on an instance where an admin lowered
// MAX_BULK_UPLOAD_COUNT. Split and retry within the limit the server just
// reported instead of failing every file in the chunk.
export async function uploadFilesWithinServerLimit(
  files: File[],
  skipAi: boolean,
  token: string | null | undefined,
  onProgress: (percent: number) => void
): Promise<BulkUploadResponse> {
  try {
    return await uploadBulkItemsChunk(files, skipAi, token, onProgress);
  } catch (error) {
    const limit =
      error instanceof ApiError && error.status === 400
        ? bulkUploadLimitFromDetail(error.message)
        : null;
    if (limit && limit > 0 && limit < files.length) {
      const responses: BulkUploadResponse[] = [];
      for (let i = 0; i < files.length; i += limit) {
        responses.push(
          await uploadFilesWithinServerLimit(files.slice(i, i + limit), skipAi, token, onProgress)
        );
      }
      return mergeBulkUploadResponses(responses);
    }
    throw error;
  }
}

export function mergeBulkUploadResponses(responses: BulkUploadResponse[]): BulkUploadResponse {
  return responses.reduce<BulkUploadResponse>(
    (acc, response) => ({
      total: acc.total + response.total,
      successful: acc.successful + response.successful,
      failed: acc.failed + response.failed,
      results: [...acc.results, ...response.results],
    }),
    { total: 0, successful: 0, failed: 0, results: [] }
  );
}

export function tagProcessingLabel(
  item: Pick<Item, 'ai_started_at' | 'processing_kind'>
): 'queued' | 'analyzing' | 'removing_background' | 'rotating' {
  if (item.processing_kind === 'background_removal') {
    return 'removing_background';
  }
  if (item.processing_kind === 'rotate') {
    return 'rotating';
  }
  return item.ai_started_at ? 'analyzing' : 'queued';
}

export function formatAnalyzingElapsed(aiStartedAt: string, now: number = Date.now()): string {
  const elapsedSeconds = Math.max(0, Math.floor((now - new Date(aiStartedAt).getTime()) / 1000));
  if (elapsedSeconds < 60) {
    return `${elapsedSeconds}s`;
  }
  const minutes = Math.floor(elapsedSeconds / 60);
  const seconds = elapsedSeconds % 60;
  return `${minutes}m ${seconds}s`;
}

export function formatDurationSeconds(seconds: number | null | undefined): string | null {
  if (seconds === null || seconds === undefined) {
    return null;
  }
  const whole = Math.max(0, Math.round(seconds));
  if (whole < 60) {
    return `${whole}s`;
  }
  return `${Math.floor(whole / 60)}m ${whole % 60}s`;
}

export interface QueueSummary {
  batchTotal: number;
  batchDone: number;
  batchFailed: number;
  remaining: number;
  percentComplete: number;
}

export function deriveQueueSummary(progress?: TaggingProgress): QueueSummary {
  const batchTotal = progress?.batch_total ?? 0;
  const batchDone = progress?.batch_completed ?? 0;
  const batchFailed = progress?.batch_failed ?? 0;
  // Failures count toward the bar but not toward "analyzed", so a run that ends
  // with some errors still fills rather than stalling short of the end.
  const settled = batchDone + batchFailed;
  return {
    batchTotal,
    batchDone,
    batchFailed,
    remaining: progress?.processing ?? 0,
    percentComplete: batchTotal > 0 ? Math.round((settled / batchTotal) * 100) : 0,
  };
}

function failedChunkResponse(files: File[], error: unknown): BulkUploadResponse {
  const message =
    error instanceof ApiError || error instanceof NetworkError
      ? error.message
      : 'Failed to upload items';
  return {
    total: files.length,
    successful: 0,
    failed: files.length,
    results: files.map((file) => ({
      filename: file.name,
      success: false,
      error: message,
    })),
  };
}

export interface BulkStageResult {
  // Count of files durably staged in the upload queue - already committed
  // to IndexedDB and safe to close the tab on, even though the actual
  // upload is still running in the background (see lib/upload-manager.ts).
  staged: number;
  // Real, synchronous upload results for files that couldn't be durably
  // staged (e.g. IndexedDB quota exhaustion) and went through today's
  // direct chunk-upload path instead. Null if every file was staged.
  unprotected: BulkUploadResponse | null;
}

export function useBulkCreateItems() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();
  const [uploadProgress, setUploadProgress] = useState(0);

  const mutation = useMutation({
    mutationFn: async ({
      files,
      skipAi = false,
    }: {
      files: File[];
      skipAi?: boolean;
    }): Promise<BulkStageResult> => {
      const { staged, unprotected: unprotectedFiles } = await enqueueFiles(files, skipAi);
      if (staged.length > 0) {
        void startDrain();
      }

      let unprotected: BulkUploadResponse | null = null;
      if (unprotectedFiles.length > 0) {
        const token = session?.accessToken || getAccessToken();
        const serverLimit = await fetchBulkUploadLimit(queryClient);
        const chunkSize = Math.min(BULK_UPLOAD_CHUNK_SIZE, serverLimit ?? BULK_UPLOAD_CHUNK_SIZE);
        const chunks = chunkArray(unprotectedFiles, chunkSize);
        const responses: BulkUploadResponse[] = [];

        for (let i = 0; i < chunks.length; i++) {
          const chunkFiles = chunks[i];
          try {
            const response = await uploadFilesWithinServerLimit(chunkFiles, skipAi, token, (chunkPercent) => {
              const overall = ((i + chunkPercent / 100) / chunks.length) * 100;
              setUploadProgress(Math.round(overall));
            });
            responses.push(response);
          } catch (error) {
            responses.push(failedChunkResponse(chunkFiles, error));
          }
          setUploadProgress(Math.round(((i + 1) / chunks.length) * 100));
        }

        unprotected = mergeBulkUploadResponses(responses);
      }

      return { staged: staged.length, unprotected };
    },
    onMutate: () => {
      setUploadProgress(0);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
    },
    onSettled: () => {
      setUploadProgress(0);
    },
  });

  return {
    ...mutation,
    uploadProgress,
  };
}

export function useRedrawPhoto() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();
  return useMutation({
    mutationFn: ({ id, retry }: { id: string; retry: boolean }) => {
      applySessionToken(session);
      return api.post<Item>(`/items/${id}/redraw-photo`, { retry });
    },
    retry: false,
    meta: { toastsOwnErrors: true },
    onSuccess: (item) => {
      queryClient.setQueryData(queryKeys.item(item.id), item);
      queryClient.setQueriesData({ queryKey: queryKeys.items.all }, (old: ItemListResponse | undefined) =>
        old ? { ...old, items: old.items.map((current) => current.id === item.id ? item : current) } : old);
    },
    onSettled: (_, __, variables) => invalidatePrimaryImageQueries(queryClient, variables.id),
  });
}

export function useChoosePhoto() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();
  return useMutation({
    mutationFn: ({ id, choice }: { id: string; choice: 'original' | 'redrawn' }) => {
      applySessionToken(session);
      return api.post<Item>(`/items/${id}/photo/${choice}`);
    },
    retry: false,
    meta: { toastsOwnErrors: true },
    onSuccess: (item) => {
      queryClient.setQueryData(queryKeys.item(item.id), item);
      queryClient.setQueriesData({ queryKey: queryKeys.items.all }, (old: ItemListResponse | undefined) =>
        old ? { ...old, items: old.items.map((current) => current.id === item.id ? item : current) } : old);
    },
    onSettled: (_, __, variables) => invalidatePrimaryImageQueries(queryClient, variables.id),
  });
}

export function useBulkRedrawPhotos() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();
  return useMutation({
    mutationFn: (params: RedrawSelection) => {
      applySessionToken(session);
      return redrawPhotos(params);
    },
    retry: false,
    meta: { toastsOwnErrors: true },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.everyItem });
      invalidateOutfitViews(queryClient);
    },
  });
}
