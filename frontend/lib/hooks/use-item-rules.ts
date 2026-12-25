import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';

import { api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import type { Item, OutfitItem } from '@/lib/types';

export type RuleKind = 'with' | 'never';

export interface ItemRule {
  id: string;
  kind: RuleKind;
  /** The piece that holds the rule, which is also where it is removed. */
  item_id: string;
  target_type: string | null;
  /** The piece at the other end; null when a rule on this piece names a type. */
  piece: OutfitItem | null;
  /** Another piece holds this rule against this one. */
  theirs: boolean;
}

export interface NewRule {
  itemId: string;
  kind: RuleKind;
  target: { target_item_id: string } | { target_type: string };
}

export function useItemRules(itemId: string) {
  const { status } = useSession();
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: queryKeys.itemRules.item(itemId),
    queryFn: () => api.get<ItemRule[]>(`/items/${itemId}/rules`),
    enabled: status !== 'loading',
    meta: { toastsOwnErrors: true },
  });
}

/** Which of these pieces are archived. Asked one by one, since a rule does not say so. */
export function useArchivedPieces(ids: string[]): ReadonlySet<string> {
  const { status } = useSession();
  return useQueries({
    queries: Array.from(new Set(ids), (id) => ({
      queryKey: queryKeys.item(id),
      queryFn: () => api.get<Item>(`/items/${id}`),
      enabled: status !== 'loading',
      retry: false,
      meta: { toastsOwnErrors: true },
    })),
    combine: (results) => new Set(results.flatMap(({ data }) => (data?.is_archived ? [data.id] : []))),
  });
}

function useRuleMutation<Variables>(mutationFn: (variables: Variables) => Promise<unknown>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    // Both ends list the rule. Awaited, so that what comes next is said beside a fresh list.
    onSettled: () => queryClient.invalidateQueries({ queryKey: queryKeys.itemRules.all }),
    // Without a connection it fails at once, rather than going out later unseen.
    networkMode: 'always',
    meta: { toastsOwnErrors: true },
  });
}

export function useAddItemRule() {
  return useRuleMutation(({ itemId, kind, target }: NewRule) => api.post<ItemRule>(`/items/${itemId}/rules`, { kind, ...target }));
}

export function useRemoveItemRule() {
  return useRuleMutation((rule: ItemRule) => api.delete<void>(`/items/${rule.item_id}/rules/${rule.id}`));
}
