'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { MoreHorizontal } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { BulkActionToolbar } from '@/components/bulk-action-toolbar';
import { FilterWords } from '@/components/look/filter-words';
import { ListControls } from '@/components/look/list-controls';
import { GridLoading, GridMore, GridProblem, LIST_BLEED, listColumns } from '@/components/look/list-grid';
import { ScreenTitle } from '@/components/look/screen-title';
import { useListPlace } from '@/components/look/use-list-place';
import { useWide } from '@/components/look/use-wide';
import { WordRow } from '@/components/look/word-row';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { useInfiniteOutfitRecords, type OutfitRecordFilters } from '@/lib/hooks/use-outfits';
import { useOccasionsMatching } from '@/lib/hooks/use-translated-constants';
import { cn } from '@/lib/utils';
import { OutfitTile } from './outfit-tile';
import { useOutfitSelection } from './use-outfit-selection';
import { OUTFITS_PATH, useOutfitsView, WORDS, type Word } from './use-outfits-view';

// Divides by two, three and five, so that a full page ends on a full row.
const PAGE_SIZE = 30;
const PLACES = { path: OUTFITS_PATH, key: 'outfits-places' };

const EMPTY: Record<Word, string> = {
  all: 'empty.all',
  ready: 'empty.ready',
  'to-rate': 'empty.toRate',
  'my-looks': 'empty.myLooks',
  worn: 'empty.worn',
};
const WORD_NAMES: Record<Word, string> = {
  all: 'filters.all',
  ready: 'filters.readyToWear',
  'to-rate': 'filters.toRate',
  'my-looks': 'filters.lookbook',
  worn: 'filters.worn',
};
const NARROW_NAMES = {
  ready: 'filters.readyToWear',
  replacements: 'filters.replacements',
  ai: 'list.fromAi',
  pairings: 'filters.pairings',
} as const;
const NARROW_EMPTY = { replacements: 'empty.replacements', ai: 'empty.ai', pairings: 'empty.pairings' } as const;

/** The search words, once typing rests. */
function useRested(words: string) {
  const [rested, setRested] = useState(words);
  useEffect(() => {
    const timer = setTimeout(() => setRested(words), 300);
    return () => clearTimeout(timer);
  }, [words]);
  return rested;
}

export function OutfitsScreen() {
  const t = useTranslations('outfits');
  const tc = useTranslations('common');
  const tw = useTranslations('wardrobe');
  const view = useOutfitsView();
  const wide = useWide();
  const search = useRested(view.search);
  const occasionsMatching = useOccasionsMatching();
  const filters = useMemo<OutfitRecordFilters>(
    () => (search ? { ...view.filters, search, occasions: occasionsMatching(search) } : view.filters),
    // The key stands for the filters, which are a new object on every render.
    [view.key, search, occasionsMatching], // eslint-disable-line react-hooks/exhaustive-deps
  );
  const query = useInfiniteOutfitRecords(filters, PAGE_SIZE, true);
  // Every outfit, whatever the list below is narrowed to.
  const everything = useInfiniteOutfitRecords({ view: 'collection' }, PAGE_SIZE, true);
  const outfits = useMemo(() => query.data?.pages.flatMap((page) => page.outfits) ?? [], [query.data]);
  const total = query.data?.pages[0]?.total ?? 0;
  const pages = query.data?.pages.length ?? 0;

  const selection = useOutfitSelection({ filters, view: view.key, outfits, total });
  const stopSelecting = useRef(() => {});
  stopSelecting.current = selection.stop;
  const selecting = selection.selecting && view.canSelect;
  const onLink = useCallback(() => stopSelecting.current(), []);
  const { hasNextPage, isFetching, isError, fetchNextPage } = query;
  // While the words settle, the list on screen is still the earlier search's: none of it is this view's.
  const settled = search === view.search;
  const all = pages > 0 && !hasNextPage && !isFetching;
  const loaded = useMemo(
    () => (settled ? { view: view.key, pages, all } : { view: '', pages: 0 }),
    [settled, view.key, pages, all],
  );
  const place = useListPlace(PLACES, view.key, loaded, view.key, onLink);

  useEffect(() => {
    if (loaded.pages > 0 && loaded.pages < place.pages && hasNextPage && !isFetching && !isError) void fetchNextPage();
  }, [loaded.pages, place.pages, hasNextPage, isFetching, isError, fetchNextPage]);

  const list = { isFetching, isError, hasMore: settled && Boolean(hasNextPage), loadedPages: pages };
  const viewLabel = tw('closet.view', { count: view.across });
  const words = {
    search: t('search'),
    closeSearch: t('list.closeSearch'),
    filterCount: t('list.filterCount', { count: view.filterCount }),
    matches: t('list.matches', { count: total }),
    show: t('list.show', { count: total }),
  };
  const [only] = view.narrowed;

  let empty = null;
  if (query.data && outfits.length === 0) {
    const oneSource = only && only !== 'ready' && view.narrowed.length === 1 && view.word === 'all';
    const emptyKey = view.search || (view.narrowed.length > 0 && !oneSource)
      ? 'list.noMatch'
      : oneSource
        ? NARROW_EMPTY[only]
        : EMPTY[view.word];
    empty = (
      <div className="flex flex-col items-center gap-4 px-4 py-16 text-center">
        <p className="max-w-sm text-muted-foreground">{t(emptyKey)}</p>
        {view.clearable ? (
          <Button variant="outline" className="h-11" onClick={view.clear}>{tw('errors.clearFilters')}</Button>
        ) : (view.word === 'all' || view.word === 'my-looks') && (
          <Button asChild className="h-11">
            <Link href={`${OUTFITS_PATH}/new`}>{t('newOutfit')}</Link>
          </Button>
        )}
      </div>
    );
  }

  return (
    <div className="flex flex-col">
      <div>
        <ScreenTitle
          className="gap-x-4"
          titles={[
            { label: t('build.title'), href: `${OUTFITS_PATH}/new` },
            { label: t('build.outfits'), count: everything.data?.pages[0]?.total },
          ]}
          action={
            <>
              <button type="button" className="min-h-11 min-w-11 uppercase max-[389px]:hidden lg:hidden" onClick={view.toggleAcross}>
                {viewLabel}
              </button>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <button type="button" aria-label={t('list.menu')} className="-mr-3 flex h-11 w-11 items-center justify-center">
                    <MoreHorizontal aria-hidden className="h-5 w-5" />
                  </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem asChild className="min-h-11">
                    <Link href={`${OUTFITS_PATH}/new`}>{t('newOutfit')}</Link>
                  </DropdownMenuItem>
                  {view.canSelect && (
                    <DropdownMenuItem className="min-h-11" onSelect={selection.start}>{t('bulkActions.select')}</DropdownMenuItem>
                  )}
                  <DropdownMenuItem className="min-h-11 min-[390px]:hidden" onSelect={view.toggleAcross}>
                    {viewLabel}
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </>
          }
        />
        <WordRow
          label={t('list.groups')}
          words={WORDS.map((word) => ({ key: word, name: t(WORD_NAMES[word]) }))}
          current={view.word}
          onChoose={view.chooseWord}
        />
      </div>

      {selecting && (
        // Keeps the last captions clear of the toolbar.
        <>
          <div aria-hidden className="order-last h-24 shrink-0" />
          <BulkActionToolbar
            selection={selection.selection}
            totalItems={total}
            pageItems={outfits.length}
            onSelectAll={selection.selectLoaded}
            // The list still shows the earlier words, so "all matching" would mean another set.
            onSelectAllMatching={search === view.search ? selection.selectMatching : undefined}
            onClear={selection.clear}
            onDone={selection.stop}
            onDelete={selection.remove}
            isDeleting={selection.deleting}
            variant="outfits"
          />
        </>
      )}

      <div className="flex flex-col lg:flex-row lg:items-start lg:gap-6">
        <ListControls
          view={view}
          words={words}
          searchId="outfits-search"
          wide={wide}
          total={query.isError && outfits.length === 0 ? null : query.data ? total : undefined}
          hidden={selecting}
          onSearch={selection.stop}
        >
          <FilterWords
            label={t('list.only')}
            choices={view.offered.map((name) => ({
              key: name,
              name: t(NARROW_NAMES[name]),
              on: view.narrowed.includes(name),
              pick: () => view.toggle(name),
            }))}
          />
        </ListControls>
        <div className="min-w-0 flex-1">
          {query.isLoading ? (
            <GridLoading across={view.across} />
          ) : (
            <>
              {empty}
              {outfits.length > 0 && (
                <ul className={cn(listColumns(view.across), LIST_BLEED)}>
                  {outfits.map((outfit) => (
                    <OutfitTile
                      key={outfit.id}
                      outfit={outfit}
                      across={view.across}
                      selecting={selecting}
                      selected={selection.isSelected(outfit.id)}
                      onSelect={selection.select}
                    />
                  ))}
                </ul>
              )}
              {query.isError && <GridProblem message={t('loadError')} />}
              <GridMore list={list} onMore={place.loadMore} />
            </>
          )}
        </div>
      </div>
    </div>
  );
}
