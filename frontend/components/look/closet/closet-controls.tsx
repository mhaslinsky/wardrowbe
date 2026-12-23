'use client';

import { useEffect, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { Archive, Droplets, Heart, X } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { ActionBar } from '@/components/look/action-bar';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { useClothingTypes } from '@/lib/hooks/use-translated-constants';
import { cn } from '@/lib/utils';
import { ClosetView, SORT_OPTIONS } from './use-closet-view';

/** Search and Filter at the thumb, and what each of them opens. */
export function ClosetControls({ view, hidden, onSearch }: {
  view: ClosetView;
  /** While selecting, the toolbar takes this place; a search from the top bar still has to work. */
  hidden: boolean;
  onSearch: () => void;
}) {
  const t = useTranslations('wardrobe');
  const tc = useTranslations('common');
  const searchParams = useSearchParams();
  const router = useRouter();
  const clothingTypes = useClothingTypes();
  const [open, setOpen] = useState<'search' | 'filter' | null>(() => (view.search ? 'search' : null));
  const input = useRef<HTMLInputElement>(null);
  const focusWanted = useRef(false);
  const panel = useRef<HTMLDivElement>(null);
  // Words that narrow the closet stay in sight.
  const shown = open ?? (view.search ? 'search' : null);

  const closeFilter = () => {
    setOpen(null);
    document.querySelector<HTMLElement>('[data-action-bar] > :last-child')?.focus();
  };

  useEffect(() => {
    if (shown === 'filter') panel.current?.focus();
  }, [shown]);

  const openSearch = () => {
    if (hidden) onSearch();
    focusWanted.current = true;
    setOpen('search');
    input.current?.focus();
  };

  useEffect(() => {
    if (hidden || open !== 'search' || !focusWanted.current) return;
    focusWanted.current = false;
    input.current?.focus();
  }, [open, hidden]);

  const latestOpen = useRef(openSearch);
  latestOpen.current = openSearch;
  useEffect(() => {
    const wanted = () => latestOpen.current();
    window.addEventListener('closet-search', wanted);
    return () => window.removeEventListener('closet-search', wanted);
  }, []);

  // Search in the top bar arrives as ?find=1: put the cursor in the box, once per press.
  useEffect(() => {
    if (!searchParams.has('find')) return;
    openSearch();
    const params = new URLSearchParams(searchParams.toString());
    params.delete('find');
    const next = params.toString();
    router.replace(next ? `/dashboard/wardrobe?${next}` : '/dashboard/wardrobe', { scroll: false });
  }, [searchParams, router]);

  if (hidden) return null;

  return (
    <>
      <ActionBar
        first={{ label: tc('search'), onClick: openSearch }}
        second={{
          label: view.filterCount > 0 ? t('closet.filterCount', { count: view.filterCount }) : tc('filter'),
          onClick: () => (shown === 'filter' ? closeFilter() : setOpen('filter')),
          main: true,
        }}
      />
      {shown && (
        <>
          {/* Room to scroll the last pieces above the panel. */}
          <div aria-hidden className={cn('order-last shrink-0', shown === 'filter' ? 'h-60' : 'h-16')} />
          <div
            ref={panel}
            tabIndex={-1}
            role={shown === 'filter' ? 'region' : undefined}
            aria-label={shown === 'filter' ? tc('filter') : undefined}
            onKeyDown={(event) => {
              // An open list inside the panel takes its own Escape.
              if (shown === 'filter' && event.key === 'Escape' && !event.defaultPrevented) closeFilter();
            }}
            className="fixed inset-x-0 bottom-[var(--dock)] z-40 border-t bg-background px-4 py-2"
          >
            {shown === 'search' ? (
              <div className="mx-auto flex max-w-3xl items-center gap-2">
                <Input
                  ref={input}
                  id="closet-search"
                  type="search"
                  aria-label={t('search')}
                  placeholder={t('search')}
                  value={view.search}
                  onChange={(event) => view.setSearch(event.target.value)}
                  onFocus={() => setOpen('search')}
                  className="h-11"
                />
                <button
                  type="button"
                  aria-label={t('closet.closeSearch')}
                  className="flex h-11 w-11 shrink-0 items-center justify-center"
                  onClick={() => {
                    view.setSearch('');
                    setOpen(null);
                  }}
                >
                  <X aria-hidden className="h-5 w-5" />
                </button>
              </div>
            ) : (
              <div className="mx-auto flex max-w-3xl flex-wrap items-center gap-2">
                {view.search && (
                  <div className="flex w-full items-center justify-between gap-2">
                    <p className="min-w-0 truncate text-text">{`${tc('search')}: ${view.search}`}</p>
                    <Button
                      variant="ghost"
                      className="h-11 shrink-0"
                      onClick={() => {
                        view.setSearch('');
                        panel.current?.focus();
                      }}
                    >
                      {tc('clear')}
                    </Button>
                  </div>
                )}
                <Select value={String(view.sortIndex)} onValueChange={(value) => view.chooseSort(Number(value))}>
                  <SelectTrigger aria-label={tc('sort')} className="h-11 w-44">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {SORT_OPTIONS.map((option, index) => (
                      <SelectItem key={option.message} value={String(index)}>{t(`sort.${option.message}`)}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <Select value={view.type} onValueChange={view.chooseType}>
                  <SelectTrigger aria-label={t('closet.type')} className="h-11 w-40">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">{t('allTypes')}</SelectItem>
                    {clothingTypes.map((type) => (
                      <SelectItem key={type.value} value={type.value}>{type.label}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <Button
                  variant={view.needsWash ? 'default' : 'outline'}
                  aria-pressed={view.needsWash}
                  className="h-11 gap-1.5"
                  onClick={() => view.setNeedsWash(!view.needsWash)}
                >
                  <Droplets aria-hidden className="h-4 w-4" />
                  {t('needsWash')}
                </Button>
                <Button
                  variant={view.favorite ? 'default' : 'outline'}
                  aria-pressed={view.favorite}
                  className="h-11 gap-1.5"
                  onClick={() => view.setFavorite(!view.favorite)}
                >
                  <Heart aria-hidden className="h-4 w-4" />
                  {t('favorites')}
                </Button>
                <Button
                  variant={view.archived ? 'default' : 'outline'}
                  aria-pressed={view.archived}
                  className="h-11 gap-1.5"
                  onClick={() => view.setArchived(!view.archived)}
                >
                  <Archive aria-hidden className="h-4 w-4" />
                  {t('archive.filter')}
                </Button>
                {view.filterCount > 0 && (
                  <Button variant="ghost" className="h-11 gap-1" onClick={view.clear}>
                    <X aria-hidden className="h-4 w-4" />
                    {t('clearFilters')}
                  </Button>
                )}
              </div>
            )}
          </div>
        </>
      )}
    </>
  );
}
