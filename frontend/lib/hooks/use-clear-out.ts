import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import { invalidateArchiveViews } from '@/lib/hooks/use-items';
import { applySessionToken, useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import type { Item } from '@/lib/types';

export type ClearOutReason = 'doesnt_fit' | 'not_my_style';
export interface ClearOutAnswer {
  outcome: 'keep' | 'not_logged' | 'saving' | 'wear_more' | 'sell' | 'donate';
  reason?: ClearOutReason;
}
export interface ClearOutPiece {
  item: Item;
  added_on: string;
  turned_down: number;
}
export interface ClearOutDeck {
  pieces: ClearOutPiece[];
  total: number;
  log_since: string | null;
  days_logged: number;
}

/** One visit: the pieces are read once and stay until the page is left. */
export function useClearOut() {
  const { status } = useSession();
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: queryKeys.clearOut,
    queryFn: () => api.get<ClearOutDeck>('/clear-out'),
    enabled: status !== 'loading',
    staleTime: Infinity,
    gcTime: 0,
    meta: { toastsOwnErrors: true },
  });
}

// `always`: offline, an answer fails at once. Held back, it would be sent after the page and its Undo are gone.
export function useAnswerClearOut() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();
  return useMutation({
    networkMode: 'always',
    meta: { toastsOwnErrors: true },
    mutationFn: ({ id, answer }: { id: string; answer: ClearOutAnswer }) => {
      applySessionToken(session);
      return api.put(`/clear-out/${id}`, answer);
    },
    onSettled: (_data, _error, { id }) => invalidateArchiveViews(queryClient, [id]),
  });
}

export function useUndoClearOut() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();
  return useMutation({
    networkMode: 'always',
    meta: { toastsOwnErrors: true },
    mutationFn: (id: string) => {
      applySessionToken(session);
      return api.delete(`/clear-out/${id}`);
    },
    onSettled: (_data, _error, id) => invalidateArchiveViews(queryClient, [id]),
  });
}
