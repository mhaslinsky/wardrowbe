'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { queryKeys } from './query-keys';
import type { Item } from '@/lib/types';
import { invalidateItemCaches, invalidateOutfitCaches } from './cache-invalidation';
import { applySessionToken, useSetTokenIfAvailable } from './use-session-token';
import { draftFields, readPieceDraft, settleDraft } from './use-piece-draft';

export interface ConsideringEntry {
  state: 'considering' | 'passed' | 'bought';
  passed_reason: string | null;
  source_url: string | null;
  price: string | null;
  currency: string;
  planned_size: string | null;
  item: Item;
  // Only the reply to a purchase fills it.
  combined?: CombinedOutfits[];
}
export interface CombinedOutfits {
  outfit_id: string;
  from_ids: string[];
}
export function combinedCount(combined: CombinedOutfits[] | undefined) {
  return (combined ?? []).reduce((count, group) => count + 1 + group.from_ids.length, 0);
}
export interface PurchaseEdit {
  name: string | null;
  price: string | null;
  currency: string;
  planned_size: string | null;
}
export type EditFields = Partial<PurchaseEdit> & { notes?: string | null; source_url?: string | null };
type Change = { id: string } & (
  { action: 'edit'; fields: EditFields } | { action: 'passed'; reason: string } | { action: 'bought' | 'restore' }
);

export class DraftNotSaved extends Error {}

// A bought piece cannot be edited, so words still unsaved go first or nothing is bought.
async function saveDraft(itemId: string) {
  for (let draft = readPieceDraft(itemId); draft; draft = readPieceDraft(itemId)) {
    const fields = draftFields(draft);
    try {
      if (Object.keys(fields).length) await api.patch(`/considering/${itemId}`, fields);
    } catch {
      throw new DraftNotSaved();
    }
    settleDraft(itemId, draft);
  }
}

export function useConsideringEntry(itemId: string) {
  const { data: session, status } = useSession();
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: queryKeys.considering.entry(session?.user?.email, itemId),
    queryFn: () => api.get<ConsideringEntry>(`/considering/${encodeURIComponent(itemId)}`),
    enabled: status !== 'loading',
    meta: { toastsOwnErrors: true },
  });
}

export function useConsidering(state: 'considering' | 'passed') {
  const { data: session, status } = useSession();
  useSetTokenIfAvailable();
  const shelf = useQuery({
    queryKey: queryKeys.considering.list(session?.user?.email, state),
    queryFn: () => api.get<ConsideringEntry[]>('/considering', { params: { state } }),
    enabled: status !== 'loading',
    meta: { toastsOwnErrors: true },
  });
  const change = useConsideringChange();
  return { shelf, change };
}

export function useConsideringChange() {
  const { data: session } = useSession();
  const client = useQueryClient();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: async (request: Change) => {
      applySessionToken(session);
      if (request.action === 'bought') await saveDraft(request.id);
      if (request.action === 'edit') return api.patch<ConsideringEntry>(`/considering/${request.id}`, request.fields);
      return api.post<ConsideringEntry>(`/considering/${request.id}/${request.action}`,
        request.action === 'passed' ? { reason: request.reason } : undefined);
    },
    onSuccess: (result) => {
      client.setQueryData(queryKeys.considering.entry(session?.user?.email, result.item.id), result);
      for (const target of ['considering', 'passed'] as const) {
        client.setQueryData<ConsideringEntry[]>(queryKeys.considering.list(session?.user?.email, target), (current) => {
          if (!current) return current;
          const others = current.filter((entry) => entry.item.id !== result.item.id);
          return result.state === target ? [result, ...others] : others;
        });
      }
    },
    onSettled: (_result, _error, request) => {
      client.invalidateQueries({ queryKey: queryKeys.considering.all });
      invalidateItemCaches(client, request.id);
      invalidateOutfitCaches(client);
      client.invalidateQueries({ queryKey: queryKeys.everyOutfit });
      client.invalidateQueries({ queryKey: queryKeys.outfitPreviews });
      client.invalidateQueries({ queryKey: queryKeys.familyOutfits.all });
    },
  });
}
