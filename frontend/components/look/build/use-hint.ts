import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';

import { api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import { ITEM_ROLE } from '@/lib/studio/canonical-order';
import { HINT_TEXT } from './hint-text';
import { rowOfType, toPiece, type BuildPiece } from './pieces';

const ASK_AFTER_MS = 400;
// The codes for a rule the person set on a piece.
const OWN_RULES = ['never_with', 'wear_with'];
// The server takes no more than this.
const MOST_PIECES = 20;

interface HintAnswer {
  hints: { code: string; asked_by: string; broken_by: string | null; fixes: Parameters<typeof toPiece>[0][] }[];
}

export interface Hint {
  /** The key of its words. */
  text: string;
  askedBy: string;
  /** The piece to swap out; null when something is missing instead. */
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

  // The answers tell which pieces have their own rules, which avoids a call per piece.
  const [ruled, setRuled] = useState<readonly string[]>([]);
  const asking = items.length > 0 && settled === pieces && items.length <= MOST_PIECES;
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
  const learned = (asking && data?.hints || [])
    .filter((hint) => OWN_RULES.includes(hint.code) && !ruled.includes(hint.asked_by))
    .map((hint) => hint.asked_by);
  if (learned.length > 0) setRuled([...ruled, ...learned]);
  const hasPlace = items.some((item) => ITEM_ROLE[item.type] === 'socks' || ruled.includes(item.id));
  const found = asking && isSuccess && hiddenFor === null
    ? data.hints.find((hint) => hint.code in HINT_TEXT) : undefined;
  const broken = items.find((item) => item.id === found?.broken_by);
  const hint: Hint | null = found ? {
    text: HINT_TEXT[found.code],
    askedBy: found.asked_by,
    brokenBy: found.broken_by,
    // The server treats a sweater and a t-shirt as the same place, while Build has a row for each.
    fitting: found.fixes.map(toPiece).filter((piece) => !broken || rowOfType(piece.type) === rowOfType(broken.type)),
  } : null;

  return { hint, hasPlace, pieces, hide: () => setHiddenFor(pieces) };
}
