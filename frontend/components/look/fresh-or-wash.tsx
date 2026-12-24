'use client';

import { useState } from 'react';
import { useQueries } from '@tanstack/react-query';
import { useTranslations } from 'next-intl';
import { WordRow } from '@/components/look/word-row';
import { api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import { useWearUndone } from '@/lib/hooks/use-day-outfits';
import { usePutInWash } from '@/lib/hooks/use-items';
import type { LoggedWear } from '@/lib/hooks/use-logged-wear';
import { usePreferences } from '@/lib/hooks/use-preferences';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { useWearsBetween } from '@/lib/hooks/use-wears';
import type { Item } from '@/lib/types';

/** Asks about each piece of a wear whose type is set to "I'll mark it". */
export function FreshOrWash({ wear, className }: { wear: LoggedWear | null; className?: string }) {
  return wear && <WornPieces key={wear.wearId} {...wear} className={className} />;
}

function WornPieces({ wearId, day, className }: LoggedWear & { className?: string }) {
  const nav = useTranslations('nav');
  const modes = usePreferences().data?.laundry_modes ?? {};
  const undone = useWearUndone(wearId);
  // Read from the wears, so that undoing the wear anywhere takes the question away.
  const { data: wears } = useWearsBetween(day, day, Object.values(modes).includes('manual'));
  const [marked, setMarked] = useState<string[]>([]);
  const pieces = (wears?.find((entry) => entry.wear_id === wearId)?.outfit.items ?? [])
    .filter(({ type }) => modes[type] === 'manual' && type !== 'glasses');
  const reads = useQueries({
    queries: pieces.map(({ id }) => ({
      queryKey: queryKeys.item(id),
      queryFn: () => api.get<Item>(`/items/${id}`),
      staleTime: 0,
      meta: { toastsOwnErrors: true },
    })),
  });
  // An item cached before the wear cannot say whether it was washed or worn after that day.
  const asked = reads.flatMap(({ data: item, isError, isFetchedAfterMount }) => {
    if (!item || isError || !isFetchedAfterMount) return [];
    if (marked.includes(item.id)) return [item];
    const since = [item.last_worn_at, item.last_washed_at].some((date) => !!date && date > day);
    // Put in the wash would send the clean copies too.
    const inWash = item.needs_wash || item.clean_count < item.quantity;
    return inWash || since ? [] : [item];
  });
  if (undone || !asked.length) return null;

  return (
    <section aria-label={nav('washing')} className={className}>
      <ul className="border-t">
        {asked.map((item) => (
          <Piece key={item.id} item={item} onMark={() => setMarked((ids) => [...ids, item.id])} />
        ))}
      </ul>
    </section>
  );
}

function Piece({ item, onMark }: { item: Item; onMark: () => void }) {
  const day = useTranslations('outfits.day');
  const wardrobe = useTranslations('wardrobe');
  const typeLabel = useTypeLabel();
  const putInWash = usePutInWash();
  const needsWash = item.needs_wash || putInWash.isPending || putInWash.isSuccess;
  const name = item.name || typeLabel(item.type);

  return (
    <li className="flex min-h-14 flex-wrap items-center justify-between gap-x-4 border-b py-1">
      <span className="min-w-0 flex-[1_1_8rem] break-words text-text">{name}</span>
      <WordRow
        label={name}
        words={[
          // Only Mark Washed takes a piece out of the wash, and that writes a wash to its history.
          { key: 'fresh', name: day('fresh'), disabled: needsWash },
          { key: 'wash', name: wardrobe('needsWash') },
        ]}
        current={needsWash ? 'wash' : 'fresh'}
        onChoose={(choice) => {
          if (choice !== 'wash' || needsWash) return;
          onMark();
          putInWash.mutate(item.id);
        }}
      />
    </li>
  );
}
