import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';

import { api } from '@/lib/api';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import type { WearReply } from '@/lib/hooks/use-logged-wear';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { queryKeys } from '@/lib/hooks/query-keys';
import { invalidateEveryItemWearCache, invalidateOutfitViews } from '@/lib/hooks/cache-invalidation';

export interface StudioCreatePayload {
  items: string[];
  occasion: string;
  name?: string;
  name_is_suggestion?: boolean;
  scheduled_for?: string | null;
  mark_worn?: boolean;
  source_item_id?: string | null;
  /** The outfit these pieces came from, which the save must not change. */
  starts_from?: string;
}

export function useCreateStudioOutfit() {
  const qc = useQueryClient();
  useSetTokenIfAvailable();
  return useMutation({
    // Build words its own errors, some unlike the server's.
    meta: { toastsOwnErrors: true },
    mutationFn: (payload: StudioCreatePayload) =>
      api.post<Outfit & WearReply>('/outfits/studio', payload),
    onSuccess: (_, payload) => {
      invalidateOutfitViews(qc);
      qc.invalidateQueries({ queryKey: queryKeys.analytics.all });
      qc.invalidateQueries({ queryKey: queryKeys.learning.all });
      if (payload.mark_worn) invalidateEveryItemWearCache(qc);
    },
  });
}

export interface WoreInsteadPayload {
  items: string[];
  rating?: number;
  comment?: string;
  scheduled_for?: string | null;
}

export function useCreateWoreInstead(originalOutfitId: string) {
  const qc = useQueryClient();
  useSetTokenIfAvailable();
  return useMutation({
    mutationFn: (payload: WoreInsteadPayload) =>
      api.post<Outfit>(`/outfits/${originalOutfitId}/wore-instead`, payload),
    onSuccess: () => {
      invalidateOutfitViews(qc);
      qc.invalidateQueries({ queryKey: queryKeys.analytics.all });
      qc.invalidateQueries({ queryKey: queryKeys.learning.all });
      invalidateEveryItemWearCache(qc);
    },
  });
}

export function useCloneToLookbook(sourceOutfitId: string) {
  const qc = useQueryClient();
  useSetTokenIfAvailable();
  return useMutation({
    mutationFn: (payload: { name: string }) =>
      api.post<Outfit>(`/outfits/${sourceOutfitId}/clone-to-lookbook`, payload),
    onSuccess: () => {
      invalidateOutfitViews(qc);
    },
  });
}

export function useWearToday(templateId: string) {
  const qc = useQueryClient();
  useSetTokenIfAvailable();
  return useMutation({
    mutationFn: (payload: { scheduled_for?: string | null }) =>
      api.post<Outfit & WearReply>(`/outfits/${templateId}/wear-today`, payload),
    onSuccess: () => {
      invalidateOutfitViews(qc);
      invalidateEveryItemWearCache(qc);
    },
  });
}

export interface PatchOutfitPayload {
  name?: string;
  items?: string[];
}

export function usePatchOutfit() {
  const qc = useQueryClient();
  useSetTokenIfAvailable();
  return useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: PatchOutfitPayload }) =>
      api.patch<Outfit>(`/outfits/${id}`, payload),
    onSuccess: () => invalidateOutfitViews(qc),
  });
}
