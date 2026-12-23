'use client';

import { useQuery } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { z } from 'zod';
import { api } from '@/lib/api';
import { queryKeys } from './query-keys';
import { useSetTokenIfAvailable } from './use-session-token';

const duplicateSchema = z.object({
  item_id: z.string(),
  comparisons: z.array(z.object({ status: z.string() })),
});
const evidenceSchema = z.object({
  sources: z.record(z.object({ excerpt: z.string().nullish(), item_id: z.string().nullish() })),
  facts: z.array(z.object({ fact_id: z.string(), source_id: z.string() })),
  size: z.object({ status: z.enum(['known', 'conflict', 'unknown']), recommended_size_fact_ids: z.array(z.string()) }),
  skip: z.object({ status: z.enum(['match', 'unresolved', 'no_match']), unresolved: z.array(z.unknown()) }),
  feel: z.object({
    references: z.array(z.object({ item_id: z.string() })),
    fiber_notes: z.array(z.object({ source_id: z.string(), quote: z.string().nullish() })),
  }),
  duplicates: z.object({ matches: z.array(duplicateSchema), unresolved: z.array(duplicateSchema) }),
});
export type ConsideringEvidence = z.infer<typeof evidenceSchema>;

// The buy check's "something very close" rule; app/services/buy_check_service.py owns the number.
const CLOSE_FIELDS = 3;

export function similarPieceId(evidence: ConsideringEvidence): string | undefined {
  const close = evidence.duplicates.unresolved.find(
    (row) => row.comparisons.filter((comparison) => comparison.status === 'match').length >= CLOSE_FIELDS,
  );
  return (evidence.duplicates.matches[0] ?? close)?.item_id;
}

export function useConsideringEvidence(itemId: string, enabled: boolean) {
  const { data: session, status } = useSession();
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: queryKeys.considering.evidence(session?.user?.email, itemId),
    queryFn: async () => evidenceSchema.parse(await api.get<unknown>(`/considering/${encodeURIComponent(itemId)}/fit-evidence`)),
    enabled: enabled && status !== 'loading',
    meta: { toastsOwnErrors: true },
  });
}
