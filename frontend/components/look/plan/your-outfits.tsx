'use client';

import Link from 'next/link';
import { useMemo, useState } from 'react';
import { useTranslations } from 'next-intl';
import { GridLoading, GridMore, GridProblem, LIST_BLEED, listColumns, ShowMore, useShortList } from '@/components/look/list-grid';
import { OUTFITS_PATH, OUTFITS_PAGE_SIZE, SEARCH_LENGTH } from '@/components/look/outfits/use-outfits-view';
import type { ListedOutfit } from '@/components/look/outfits/outfit-tile';
import { useRested } from '@/components/look/use-rested';
import { Input } from '@/components/ui/input';
import { useInfiniteOutfitRecords } from '@/lib/hooks/use-outfits';
import { useOccasionsMatching } from '@/lib/hooks/use-translated-constants';
import { cn } from '@/lib/utils';
import { PLAN_HEADING, PLAN_LINK } from './styles';

/** The saved ones ready to wear, then the rest of the Outfits page. */
export function YourOutfits({ day, waiting = false, across, tile, heading, short = false }: {
  /** The day being planned. Without it the list is for logging, where Never does not hold an outfit back. */
  day?: string;
  /** The day's plan cannot be changed yet, so Build stays shut. */
  waiting?: boolean;
  across: 2 | 3;
  tile: (outfit: ListedOutfit) => React.ReactNode;
  heading?: React.ReactNode;
  /** Shows a few at a time, for a page that has more below or above. */
  short?: boolean;
}) {
  const t = useTranslations('outfits.plan');
  const to = useTranslations('outfits');
  const [typed, setTyped] = useState('');
  const search = useRested(typed);
  const occasionsMatching = useOccasionsMatching();
  const words = search ? { search, occasions: occasionsMatching(search) } : {};
  const ready = useInfiniteOutfitRecords({ view: 'all', is_lookbook: true, ready_to_wear: true, ...words }, OUTFITS_PAGE_SIZE, true);
  const readyDone = !!ready.data && !ready.hasNextPage;
  const rest = useInfiniteOutfitRecords({ view: 'collection', ...words }, OUTFITS_PAGE_SIZE, readyDone);
  const pages = useMemo(() => [...(ready.data?.pages ?? []), ...(readyDone ? rest.data?.pages ?? [] : [])], [ready.data, readyDone, rest.data]);
  const outfits = useMemo(() => {
    const usable = pages.flatMap((page) => page.outfits).filter((outfit) => !outfit.unowned_item_ids?.length && !(day && outfit.never_at));
    return Array.from(new Map(usable.map((outfit) => [outfit.id, outfit])).values());
  }, [pages, day]);
  const isError = ready.isError || rest.isError;
  const list = {
    isFetching: ready.isFetching || rest.isFetching,
    isError,
    hasMore: !readyDone || !rest.data || rest.hasNextPage,
    loadedPages: pages.length,
  };

  const fetchMore = () => void (readyDone ? rest : ready).fetchNextPage();
  const { rows, showMore } = useShortList(outfits, list, fetchMore, short, search);

  return (
    <section aria-label={t('yours')} className="space-y-2">
      <div className="flex items-center justify-between gap-3">
        {heading ?? <h2 className={PLAN_HEADING}>{t('yours')}</h2>}
        <Link
          href={`${OUTFITS_PATH}/new${day ? `?day=${day}` : ''}`}
          className={PLAN_LINK}
          aria-disabled={waiting || undefined}
          onClick={(event) => { if (waiting) event.preventDefault(); }}
        >
          {t('build')}
        </Link>
      </div>
      <Input
        type="search"
        aria-label={to('search')}
        placeholder={to('search')}
        value={typed}
        maxLength={SEARCH_LENGTH}
        onChange={(event) => setTyped(event.target.value)}
        className="h-11 lg:max-w-sm"
      />
      {outfits.length > 0 && <ul className={cn(listColumns(across), LIST_BLEED)}>{rows.map((outfit) => tile(outfit))}</ul>}
      {isError ? (
        <GridProblem message={to('loadError')} />
      ) : !outfits.length && list.isFetching ? (
        <GridLoading across={across} />
      ) : !outfits.length && !list.hasMore ? (
        <p className="py-4 text-muted-foreground">{to(search ? 'list.noMatch' : 'day.empty')}</p>
      ) : short ? (
        <ShowMore onMore={showMore} loading={list.isFetching} />
      ) : (
        <GridMore list={list} onMore={fetchMore} />
      )}
    </section>
  );
}
