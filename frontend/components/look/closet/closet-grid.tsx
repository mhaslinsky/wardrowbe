'use client';

import { useEffect, useRef } from 'react';
import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import type { Item } from '@/lib/types';
import { cn } from '@/lib/utils';
import { PieceActions, PieceTile } from './piece-tile';
import type { ClosetView } from './use-closet-view';

// The photo bands run to the edges of the screen.
const BLEED = '-mx-4 sm:-mx-6 lg:ml-0 xl:-mr-10 xl:ml-0';
const columns = (across: 2 | 3) => cn('grid lg:grid-cols-5', across === 3 ? 'grid-cols-3' : 'grid-cols-2');

export function ClosetGrid({ view, list, onMore, onAdd, selecting, isSelected, isErrorDismissed, actions }: {
  view: ClosetView;
  list: { items: Item[]; isLoading: boolean; isFetching: boolean; isError: boolean; hasMore: boolean; loadedPages: number; refetch?: () => void };
  onMore: () => void;
  onAdd: () => void;
  selecting: boolean;
  isSelected: (id: string) => boolean;
  isErrorDismissed: (item: Item) => boolean;
  actions: PieceActions;
}) {
  const t = useTranslations('wardrobe');
  const tc = useTranslations('common');
  const end = useRef<HTMLDivElement>(null);
  const canLoad = list.hasMore && !list.isFetching && !list.isError;
  const more = useRef(onMore);
  more.current = onMore;

  useEffect(() => {
    if (!canLoad || !end.current) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (!entries.some((entry) => entry.isIntersecting)) return;
        observer.disconnect();
        more.current();
      },
      { rootMargin: '800px' },
    );
    observer.observe(end.current);
    return () => observer.disconnect();
    // A page already in memory arrives without a fetch, so the count restarts the watch too.
  }, [canLoad, list.loadedPages]);

  const problem = list.isError && (
    <div className="py-8 text-center">
      <p className="text-danger">{t('errors.loadFailed')}</p>
      <Button variant="outline" className="mt-4 h-11" onClick={() => window.location.reload()}>{tc('retry')}</Button>
    </div>
  );

  if (list.isLoading) {
    return (
      <div aria-busy="true" className={cn(columns(view.across), BLEED)}>
        {Array.from({ length: 10 }, (_, index) => (
          <div key={index} className="pb-4">
            <Skeleton className="aspect-square rounded-none" />
            <Skeleton className="mx-4 mt-2 h-4 w-2/3" />
          </div>
        ))}
      </div>
    );
  }

  if (list.items.length === 0) {
    if (problem) return problem;
    const onlyGroup = view.group !== 'all' && !view.search && view.filterCount === 0;
    if (view.narrowed) {
      return (
        <div className="py-8 text-center">
          <p className="text-muted-foreground">{onlyGroup ? t('closet.emptyGroup') : t('errors.noItemsFound')}</p>
          <Button variant="outline" className="mt-4 h-11" onClick={view.clear}>
            {onlyGroup ? t('closet.showAll') : t('errors.clearFilters')}
          </Button>
        </div>
      );
    }
    if (view.archived) return <p className="py-8 text-center text-muted-foreground">{t('archive.empty')}</p>;
    return (
      <div className="flex flex-col items-center px-4 py-16 text-center">
        <h2 className="mb-2 text-title uppercase">{t('empty.title')}</h2>
        <p className="mb-6 max-w-sm text-muted-foreground">{t('empty.description')}</p>
        <Button className="h-11" onClick={onAdd}>{t('empty.addFirstItem')}</Button>
      </div>
    );
  }

  return (
    <>
      <ul className={cn(columns(view.across), BLEED)}>
        {list.items.map((item) => (
          <PieceTile
            key={item.id}
            item={item}
            across={view.across}
            selecting={selecting}
            selected={isSelected(item.id)}
            errorDismissed={isErrorDismissed(item)}
            actions={actions}
          />
        ))}
      </ul>
      {problem}
      {list.hasMore && !list.isError && (
        <div ref={end} className="flex justify-center py-4">
          <Button variant="ghost" className="h-11" disabled={list.isFetching} onClick={onMore}>
            {list.isFetching ? tc('loading') : tc('loadMore')}
          </Button>
        </div>
      )}
    </>
  );
}
