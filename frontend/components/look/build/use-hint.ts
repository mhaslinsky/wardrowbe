import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';

import { api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import { ITEM_ROLE } from '@/lib/studio/canonical-order';
import { HINT_TEXT } from './hint-text';
import { toPiece, type BuildPiece } from './pieces';

const ASK_AFTER_MS = 400;
// The server takes no more than this.
const MOST_PIECES = 20;

interface HintAnswer {
  hints: { code: string; broken_by: string | null; socks: Parameters<typeof toPiece>[0][] }[];
}

export interface Hint {
  /** The key of its words. */
  text: string;
  brokenBy: string | null;
  fitting: BuildPiece[];
}

/** What is off about the picked pieces, once they have stopped changing. A failure is no hint. */
export function useHint(items: readonly BuildPiece[]) {
  const { status } = useSession();
  const pieces = items.map((item) => item.id).sort().join();
  const [settled, setSettled] = useState('');
  const [hiddenFor, setHiddenFor] = useState<string | null>(null);
  if (hiddenFor !== null && hiddenFor !== pieces) setHiddenFor(null);

  useEffect(() => {
    const timer = setTimeout(() => setSettled(pieces), ASK_AFTER_MS);
    return () => clearTimeout(timer);
  }, [pieces]);

  // Every rule so far is about socks, so the place for a hint comes and goes with them.
  const hasPlace = items.some((item) => ITEM_ROLE[item.type] === 'socks');
  const asking = hasPlace && settled === pieces && items.length <= MOST_PIECES;
  const { data, isSuccess } = useQuery({
    queryKey: queryKeys.outfitHints(settled),
    queryFn: ({ signal }) => api.get<HintAnswer>(
      `/outfit-hints?${new URLSearchParams(settled.split(',').map((id) => ['items', id]))}`,
      { signal }
    ),
    enabled: asking && status !== 'loading',
    // Asked afresh each time: a pair may have been washed or a length corrected since.
    staleTime: 0,
    gcTime: 0,
    retry: false,
    meta: { toastsOwnErrors: true },
  });
  const found = asking && isSuccess && hiddenFor === null
    ? data.hints.find((hint) => hint.code in HINT_TEXT) : undefined;
  const hint: Hint | null = found
    ? { text: HINT_TEXT[found.code], brokenBy: found.broken_by, fitting: found.socks.map(toPiece) } : null;

  return { hint, hasPlace, pieces, hide: () => setHiddenFor(pieces) };
}
