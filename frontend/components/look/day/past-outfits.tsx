'use client';

import { useTranslations } from 'next-intl';
import { GridLoading, GridProblem, LIST_BLEED, listColumns, ShowMore, useShortList } from '@/components/look/list-grid';
import { useWearsBefore, type WearEntry } from '@/lib/hooks/use-wears';
import { cn } from '@/lib/utils';

/** Every earlier wear, newest first. */
export function PastOutfits({ day, across, tile, heading }: {
  day: string;
  across: 2 | 3;
  tile: (wear: WearEntry) => React.ReactNode;
  heading: React.ReactNode;
}) {
  const t = useTranslations('outfits.day');
  const to = useTranslations('outfits');
  const past = useWearsBefore(day);
  const wears = past.data?.pages.flatMap((page) => page.wears) ?? [];
  const list = { isFetching: past.isFetching, isError: past.isError, hasMore: !!past.hasNextPage };
  const { rows, showMore } = useShortList(wears, list, () => void past.fetchNextPage(), true, day);
  return (
    <section aria-label={t('past')} className="space-y-2">
      {heading}
      {rows.length > 0 && <ul className={cn(listColumns(across), LIST_BLEED)}>{rows.map(tile)}</ul>}
      {past.isError ? (
        <GridProblem message={to('loadError')} />
      ) : past.isLoading ? (
        <GridLoading across={across} />
      ) : past.data && !wears.length ? (
        <p className="py-4 text-muted-foreground">{t('empty')}</p>
      ) : (
        <ShowMore onMore={showMore} loading={past.isFetchingNextPage} />
      )}
    </section>
  );
}
