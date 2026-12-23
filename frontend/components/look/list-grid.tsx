'use client';

import { useEffect, useRef } from 'react';
import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { cn } from '@/lib/utils';

// The photo bands run to the edges of the screen.
export const LIST_BLEED = '-mx-4 sm:-mx-6 lg:ml-0 xl:-mr-10 xl:ml-0';
// In dark mode, photo backgrounds that touch read as one long bar.
export const TILE_GAP = 'gap-x-1.5';
export const listColumns = (across: 2 | 3) => cn('grid', TILE_GAP, 'lg:grid-cols-5', across === 3 ? 'grid-cols-3' : 'grid-cols-2');

export function GridLoading({ across }: { across: 2 | 3 }) {
  return (
    <div aria-busy="true" className={cn(listColumns(across), LIST_BLEED)}>
      {Array.from({ length: 10 }, (_, index) => (
        <div key={index} className="pb-4">
          <Skeleton className="aspect-square rounded-none" />
          <Skeleton className="mx-4 mt-2 h-4 w-2/3" />
        </div>
      ))}
    </div>
  );
}

export function GridProblem({ message }: { message: string }) {
  const tc = useTranslations('common');
  return (
    <div className="py-8 text-center">
      <p className="text-danger">{message}</p>
      <Button variant="outline" className="mt-4 h-11" onClick={() => window.location.reload()}>{tc('retry')}</Button>
    </div>
  );
}

/** Asks for the next page as the end comes near, with a button for when that does not happen. */
export function GridMore({ list, onMore }: {
  list: { isFetching: boolean; isError: boolean; hasMore: boolean; loadedPages: number };
  onMore: () => void;
}) {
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

  if (!list.hasMore || list.isError) return null;
  return (
    <div ref={end} className="flex justify-center py-4">
      <Button variant="ghost" className="h-11" disabled={list.isFetching} onClick={onMore}>
        {list.isFetching ? tc('loading') : tc('loadMore')}
      </Button>
    </div>
  );
}
