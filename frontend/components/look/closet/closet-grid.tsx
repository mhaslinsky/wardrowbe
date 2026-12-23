'use client';

import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';
import { GridLoading, GridMore, GridProblem, LIST_BLEED, listColumns } from '@/components/look/list-grid';
import type { Item } from '@/lib/types';
import { cn } from '@/lib/utils';
import { PieceActions, PieceTile } from './piece-tile';
import type { ClosetView } from './use-closet-view';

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
  const problem = list.isError && <GridProblem message={t('errors.loadFailed')} />;

  if (list.isLoading) {
    return <GridLoading across={view.across} />;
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
      <ul className={cn(listColumns(view.across), LIST_BLEED)}>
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
      <GridMore list={list} onMore={onMore} />
    </>
  );
}
