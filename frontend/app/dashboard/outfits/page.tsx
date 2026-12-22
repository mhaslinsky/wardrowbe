'use client';

import { Suspense, useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useLocale, useTranslations } from 'next-intl';
import { List as ListIcon, CalendarDays, Plus, Search, CheckSquare } from 'lucide-react';
import { toast } from 'sonner';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { OutfitCard } from '@/components/outfits/outfit-card';
import { OutfitCalendar } from '@/components/outfit-calendar';
import { isPairingSuggestion } from '@/lib/outfits/calendar-indicators';
import { isWornSuggestion, useSuggestionCards, useSuggestionsBetween, useWearsBetween } from '@/lib/hooks/use-wears';
import { cardOutfit } from '@/lib/hooks/use-day-outfits';
import { BulkActionToolbar, BulkSelection } from '@/components/bulk-action-toolbar';
import {
  fetchOutfitRecordPage,
  useBulkDeleteOutfits,
  useInfiniteOutfitRecords,
  type Outfit,
  type OutfitRecordFilters,
} from '@/lib/hooks/use-outfits';
import { chunkArray, cn, formatDateKey, formatShortDate, parseDateString } from '@/lib/utils';
import { useOccasionsMatching } from '@/lib/hooks/use-translated-constants';
import { useUserToday } from '@/lib/hooks/use-user';
import { GRID_PAGE_SIZE, MAX_PAGE_SIZE } from '@/lib/pagination';
import { PAIRINGS_ENABLED } from '@/lib/feature-switches';

interface MonthRef {
  year: number;
  month: number;
}

function formatMonthParam(ref: MonthRef): string {
  return `${ref.year}-${String(ref.month).padStart(2, '0')}`;
}

function parseMonthParam(val: string | null): MonthRef | null {
  if (!val) return null;
  const [y, m] = val.split('-').map(Number);
  if (!y || !m || m < 1 || m > 12) return null;
  return { year: y, month: m };
}

function shiftMonth(ref: MonthRef, delta: number): MonthRef {
  const d = new Date(ref.year, ref.month - 1 + delta, 1);
  return { year: d.getFullYear(), month: d.getMonth() + 1 };
}

type FilterChip =
  | 'all'
  | 'to-rate'
  | 'my-looks'
  | 'worn'
  | 'pairings'
  | 'replacements'
  | 'ai';

type ViewMode = 'list' | 'calendar';

const CHIP_ORDER: FilterChip[] = [
  'all',
  'to-rate',
  'my-looks',
  'worn',
  'pairings',
  'replacements',
  'ai',
];

const CHIP_KEYS: Record<FilterChip, string> = {
  all: 'filters.all',
  'to-rate': 'filters.toRate',
  'my-looks': 'filters.lookbook',
  worn: 'filters.worn',
  pairings: 'filters.pairings',
  replacements: 'filters.replacements',
  ai: 'filters.ai',
};

const EMPTY_KEYS: Record<FilterChip, string> = {
  all: 'empty.all',
  'to-rate': 'empty.toRate',
  'my-looks': 'empty.myLooks',
  worn: 'empty.worn',
  pairings: 'empty.pairings',
  replacements: 'empty.replacements',
  ai: 'empty.ai',
};

function chipToFilters(chip: FilterChip, search: string, occasions: string[]): OutfitRecordFilters {
  switch (chip) {
    case 'my-looks':
      return { view: 'all', is_lookbook: true, search, occasions };
    case 'worn':
      return { view: 'all', worn: true };
    case 'pairings':
      return { view: 'all', is_pairing: true };
    case 'replacements':
      return { view: 'all', is_replacement: true };
    case 'ai':
      return { view: 'all', source: 'scheduled,on_demand' };
    case 'to-rate':
      return { view: 'to-rate' };
    case 'all':
      return { view: 'collection' };
  }
}

async function matchingOutfitIds(
  filters: OutfitRecordFilters,
  total: number,
  excludedIds: ReadonlySet<string>,
) {
  const ids = new Set<string>();
  for (let page = 1; page <= Math.ceil(total / MAX_PAGE_SIZE); page++) {
    const result = await fetchOutfitRecordPage(filters, page, MAX_PAGE_SIZE);
    if (result.total !== total) throw new Error('Outfit selection changed');
    for (const outfit of result.outfits) ids.add(outfit.id);
  }
  if (ids.size !== total) throw new Error('Outfit selection changed');
  return Array.from(ids).filter((id) => !excludedIds.has(id));
}

function OutfitsPageContent() {
  const t = useTranslations('outfits');
  const tc = useTranslations('common');
  const locale = useLocale();
  const router = useRouter();
  const searchParams = useSearchParams();
  const requestedFilter = searchParams.get('filter') as FilterChip;
  const chips = CHIP_ORDER.filter((entry) => PAIRINGS_ENABLED || entry !== 'pairings');
  const rawFilter: FilterChip = chips.includes(requestedFilter) ? requestedFilter : 'all';
  const urlView: ViewMode = searchParams.get('view') === 'calendar' ? 'calendar' : 'list';
  const urlFilter: FilterChip =
    urlView === 'calendar' && (rawFilter === 'my-looks' || rawFilter === 'to-rate') ? 'all' : rawFilter;
  const chip: FilterChip = urlFilter;
  const view: ViewMode = urlView;
  const canSelect = view === 'list' && chip !== 'all';
  const urlMonth = parseMonthParam(searchParams.get('month'));

  const [readyToWear, setReadyToWear] = useState(false);
  const [search, setSearch] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const todayKey = useUserToday()();
  // Null until the user or URL picks a month, so that the calendar follows the profile timezone
  // once it loads instead of freezing on the browser's month from the first render.
  const [pickedMonth, setPickedMonth] = useState<MonthRef | null>(urlMonth);
  const monthRef = useMemo<MonthRef>(() => {
    if (pickedMonth) return pickedMonth;
    const today = parseDateString(todayKey);
    return { year: today.getFullYear(), month: today.getMonth() + 1 };
  }, [pickedMonth, todayKey]);
  const [selectedDate, setSelectedDate] = useState<string | null>(null);
  const [selectMode, setSelectMode] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [selection, setSelection] = useState<BulkSelection>({
    mode: 'none',
    selectedIds: new Set(),
    excludedIds: new Set(),
  });

  useEffect(() => {
    if (urlMonth && (urlMonth.year !== monthRef.year || urlMonth.month !== monthRef.month)) {
      setPickedMonth(urlMonth);
    }
  }, [urlMonth, monthRef.year, monthRef.month]);

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedSearch(search), 300);
    return () => clearTimeout(timer);
  }, [search]);

  const occasionsMatching = useOccasionsMatching();
  const filters = useMemo(
    () => ({ ...chipToFilters(chip, debouncedSearch, occasionsMatching(debouncedSearch)), ready_to_wear: readyToWear }),
    [chip, debouncedSearch, occasionsMatching, readyToWear],
  );

  const listQuery = useInfiniteOutfitRecords(filters, GRID_PAGE_SIZE, view === 'list');
  const bulkDeleteOutfits = useBulkDeleteOutfits();

  // Clear selection when filters change, but not when another page loads, so that a selection
  // can span loaded pages.
  useEffect(() => {
    setSelection({ mode: 'none', selectedIds: new Set(), excludedIds: new Set() });
  }, [chip, debouncedSearch, readyToWear]);

  useEffect(() => {
    if (!canSelect) {
      setSelectMode(false);
    }
  }, [canSelect]);

  const monthFrom = formatDateKey(new Date(monthRef.year, monthRef.month - 1, 1));
  const monthTo = formatDateKey(new Date(monthRef.year, monthRef.month, 0));
  // The grid also shows days of the months beside this one, whose wears are asked for by day.
  const outsideMonth = !!selectedDate && (selectedDate < monthFrom || selectedDate > monthTo);
  const outsideQuery = useWearsBetween(selectedDate ?? monthFrom, selectedDate ?? monthFrom, view === 'calendar' && outsideMonth);
  const wearsQuery = useWearsBetween(monthFrom, monthTo, view === 'calendar');
  const suggestionsQuery = useSuggestionsBetween(monthFrom, monthTo, view === 'calendar' && !filters.worn);

  const updateQuery = useCallback(
    (next: {
      filter?: FilterChip;
      view?: ViewMode;
      month?: MonthRef | null;
    }) => {
      const params = new URLSearchParams(searchParams.toString());

      if ('filter' in next) {
        if (!next.filter || next.filter === 'all') {
          params.delete('filter');
        } else {
          params.set('filter', next.filter);
        }
      }

      if ('view' in next) {
        if (!next.view || next.view === 'list') {
          params.delete('view');
        } else {
          params.set('view', next.view);
        }
      }

      if ('month' in next) {
        if (!next.month) {
          params.delete('month');
        } else {
          params.set('month', formatMonthParam(next.month));
        }
      }

      router.replace(
        `/dashboard/outfits${params.toString() ? `?${params}` : ''}`,
      );
    },
    [router, searchParams],
  );

  const handleChipClick = (next: FilterChip) => {
    const params = new URLSearchParams(searchParams.toString());
    if (next === 'all') {
      params.delete('filter');
    } else {
      params.set('filter', next);
    }
    setSelectedDate(null);
    router.replace(
      `/dashboard/outfits${params.toString() ? `?${params}` : ''}`,
    );
  };

  const handleViewChange = (next: ViewMode) => {
    setSelectedDate(null);
    const params = new URLSearchParams(searchParams.toString());
    if (next === 'calendar') {
      params.set('view', 'calendar');
      if (chip === 'my-looks' || chip === 'to-rate') {
        params.delete('filter');
      }
    } else {
      params.delete('view');
    }
    router.replace(
      `/dashboard/outfits${params.toString() ? `?${params}` : ''}`,
    );
  };

  const handleMonthChange = (year: number, month: number) => {
    const nextRef = { year, month };
    setPickedMonth(nextRef);
    setSelectedDate(null);
    updateQuery({ month: nextRef });
  };

  const handleShiftMonth = (delta: number) => {
    const nextRef = shiftMonth(monthRef, delta);
    setPickedMonth(nextRef);
    setSelectedDate(null);
    updateQuery({ month: nextRef });
  };

  const wears = useMemo(() => wearsQuery.data ?? [], [wearsQuery.data]);
  const wornDates = useMemo(() => wears.map((wear) => wear.local_date), [wears]);
  const suggestions = useMemo(
    () => (filters.worn ? [] : suggestionsQuery.data ?? []),
    [filters.worn, suggestionsQuery.data],
  );
  const dayWears = outsideMonth
    ? outsideQuery.data ?? []
    : selectedDate ? wears.filter((wear) => wear.local_date === selectedDate) : wears;
  // A suggested day also lists what was suggested for it and not worn.
  const chosenDay = useSuggestionCards(selectedDate ?? '', !!selectedDate && !filters.worn);
  const daySuggestions = selectedDate && !filters.worn
    ? (chosenDay.data ?? []).filter((suggestion) => suggestion.suggested_for === selectedDate
        && !isPairingSuggestion(suggestion) && !isWornSuggestion(suggestion, dayWears))
    : [];
  const calendarCards = [
    ...dayWears.map((wear) => ({ key: wear.wear_id, outfit: wear.outfit })),
    ...daySuggestions.map((row) => ({ key: row.id, outfit: cardOutfit(row) })),
  ];

  const outfits = useMemo(
    () => listQuery.data?.pages.flatMap((page) => page.outfits) ?? [],
    [listQuery.data],
  );
  const total = listQuery.data?.pages[0]?.total ?? 0;
  const listLoading = listQuery.isLoading;
  const listError = listQuery.isError;
  const calendarLoading = wearsQuery.isLoading || (outsideMonth && outsideQuery.isLoading);
  const wornFailed = wearsQuery.isError || (outsideMonth && outsideQuery.isError);
  // A request this view no longer makes keeps its old error.
  const suggestedFailed = !filters.worn && (suggestionsQuery.isError || (!!selectedDate && chosenDay.isError));
  const suggestedLoading = !filters.worn && (suggestionsQuery.isLoading || chosenDay.isLoading);
  const complete = !wornFailed && !suggestedFailed && !suggestedLoading;

  const handleToggleSelectMode = () => {
    if (!canSelect) return;
    setSelectMode((prev) => {
      if (prev) {
        setSelection({ mode: 'none', selectedIds: new Set(), excludedIds: new Set() });
      }
      return !prev;
    });
  };

  const handleSelect = (id: string, checked: boolean) => {
    if (!canSelect) return;
    setSelection((prev) => {
      if (prev.mode === 'all') {
        const next = new Set(prev.excludedIds);
        if (checked) {
          next.delete(id);
        } else {
          next.add(id);
        }
        return { ...prev, excludedIds: next };
      }
      const next = new Set(prev.selectedIds);
      if (checked) {
        next.add(id);
      } else {
        next.delete(id);
      }
      return { mode: next.size > 0 ? 'some' : 'none', selectedIds: next, excludedIds: new Set() };
    });
  };

  const handleSelectPage = () => {
    if (!canSelect) return;
    setSelection((prev) => {
      const pageFullySelected =
        (prev.mode === 'all' && prev.excludedIds.size === 0) ||
        (prev.mode === 'some' && prev.selectedIds.size === outfits.length && outfits.length > 0);
      if (pageFullySelected) {
        return { mode: 'none', selectedIds: new Set(), excludedIds: new Set() };
      }
      return { mode: 'some', selectedIds: new Set(outfits.map((o) => o.id)), excludedIds: new Set() };
    });
  };

  const handleSelectAllMatching = () => {
    if (!canSelect) return;
    setSelection({ mode: 'all', selectedIds: new Set(), excludedIds: new Set() });
  };

  const handleClearSelection = () => {
    setSelection({ mode: 'none', selectedIds: new Set(), excludedIds: new Set() });
  };

  const handleBulkDelete = async () => {
    if (!canSelect || deleting) return;
    setDeleting(true);
    let deleted = 0;
    let failed = 0;
    let refused = 0;
    try {
      // The legacy bulk route's filters can match outfits outside the record list.
      const ids = selection.mode === 'all'
        ? await matchingOutfitIds(filters, total, selection.excludedIds)
        : Array.from(selection.selectedIds);
      for (const outfitIds of chunkArray(ids, MAX_PAGE_SIZE)) {
        const result = await bulkDeleteOutfits.mutateAsync({ outfit_ids: outfitIds });
        deleted += result.deleted;
        const chunkRefused = result.refused_ids?.length ?? 0;
        refused += chunkRefused;
        failed += result.failed - chunkRefused;
      }
      handleClearSelection();
    } catch {
      if (deleted > 0) handleClearSelection();
      toast.error(t('bulkActions.deleteError'));
    } finally {
      setDeleting(false);
    }
    if (deleted > 0) toast.success(t('bulkActions.deleteSuccess', { count: deleted }));
    if (failed > 0) toast.error(t('bulkActions.deletePartialFailed', { count: failed }));
    if (refused > 0) toast.error(t('bulkActions.deleteRefused'));
  };

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">{t('title')}</h1>
          <p className="text-muted-foreground">{t('subtitle')}</p>
        </div>
        <div className="flex items-center gap-3">
          <div
            className="inline-flex rounded-full border-2 border-muted overflow-hidden"
            role="group"
            aria-label={t('viewToggle')}
          >
            <button
              type="button"
              onClick={() => handleViewChange('list')}
              aria-pressed={view === 'list'}
              className={cn(
                'inline-flex items-center gap-1.5 px-4 py-1.5 text-sm font-medium transition-colors',
                view === 'list'
                  ? 'bg-primary text-primary-foreground'
                  : 'bg-background text-muted-foreground hover:text-foreground',
              )}
            >
              <ListIcon className="h-3.5 w-3.5" />
              {t('viewList')}
            </button>
            <button
              type="button"
              onClick={() => handleViewChange('calendar')}
              aria-pressed={view === 'calendar'}
              className={cn(
                'inline-flex items-center gap-1.5 px-4 py-1.5 text-sm font-medium transition-colors border-l-2 border-muted',
                view === 'calendar'
                  ? 'bg-primary text-primary-foreground'
                  : 'bg-background text-muted-foreground hover:text-foreground',
              )}
            >
              <CalendarDays className="h-3.5 w-3.5" />
              {t('viewCalendar')}
            </button>
          </div>
          {canSelect && (
            <Button
              variant={selectMode ? 'secondary' : 'outline'}
              onClick={handleToggleSelectMode}
              disabled={deleting}
            >
              <CheckSquare className="h-4 w-4 mr-2" />
              {selectMode ? tc('cancel') : t('bulkActions.select')}
            </Button>
          )}
          <Button asChild>
            <Link href="/dashboard/outfits/new">
              <Plus className="h-4 w-4 mr-2" />
              {t('newOutfit')}
            </Link>
          </Button>
        </div>
      </div>

      {view === 'list' && (
      <div className="flex items-center gap-3 flex-wrap">
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            aria-pressed={readyToWear}
            onClick={() => { setReadyToWear(previous => !previous); setSelectMode(false); }}
            className={cn('rounded-full border-2 px-4 py-1.5 text-sm font-medium', readyToWear ? 'border-primary bg-primary/10 text-primary' : 'border-muted')}
          >
            {t('filters.readyToWear')}
          </button>
          {chips.map((filterChip) => (
            <button
              key={filterChip}
              type="button"
              onClick={() => handleChipClick(filterChip)}
              aria-pressed={chip === filterChip}
              className={cn(
                'inline-flex items-center rounded-full border-2 px-4 py-1.5 text-sm font-medium transition-all',
                chip === filterChip
                  ? 'border-primary bg-primary/10 text-primary'
                  : 'border-muted bg-background hover:border-muted-foreground/50',
              )}
            >
              {t(CHIP_KEYS[filterChip])}
            </button>
          ))}
        </div>

        {chip === 'my-looks' && (
          <div className="relative ml-auto min-w-[220px]">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
            <Input
              placeholder={t('search')}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-9 h-9"
            />
          </div>
        )}

        {listQuery.data && (
          <Badge variant="outline" className="ml-auto">
            {t('totalCount', { count: total })}
          </Badge>
        )}
      </div>
      )}

      {view === 'list' ? (
        <>
          {listError ? (
            <div className="text-center py-8 text-destructive">{t('loadError')}</div>
          ) : listLoading ? (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
              {Array.from({ length: 6 }).map((_, i) => (
                <Skeleton key={i} className="aspect-[5/4] rounded-lg" />
              ))}
            </div>
          ) : outfits.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-16 px-4 text-center">
              <p className="text-muted-foreground mb-6 max-w-sm">{t(EMPTY_KEYS[chip])}</p>
              {chip === 'my-looks' && (
                <Button asChild>
                  <Link href="/dashboard/outfits/new">
                    <Plus className="h-4 w-4 mr-2" />
                    {t('newOutfit')}
                  </Link>
                </Button>
              )}
            </div>
          ) : (
            <>
              <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
                {outfits.map((outfit) => {
                  const isSelected = selection.mode === 'all'
                    ? !selection.excludedIds.has(outfit.id)
                    : selection.selectedIds.has(outfit.id);
                  return (
                    <OutfitCard
                      key={outfit.id}
                      outfit={{
                        ...outfit,
                        items: outfit.pieces,
                        wear_count: outfit.wears.length,
                      }}
                      selectMode={selectMode && canSelect}
                      showRating
                      selected={isSelected}
                      onSelect={handleSelect}
                    />
                  );
                })}
              </div>
              {listQuery.hasNextPage && (
                <div className="flex justify-center pt-4">
                  <Button
                    variant="outline"
                    onClick={() => listQuery.fetchNextPage()}
                    disabled={listQuery.isFetchingNextPage}
                  >
                    {t('loadMore')}
                  </Button>
                </div>
              )}
            </>
          )}
        </>
      ) : (
        <div className="grid lg:grid-cols-[360px_1fr] gap-6">
          <Card className="h-fit">
            <CardContent className="p-4">
              {/* The grid shows the month, so a neighbouring day's request never blanks it. */}
              {wearsQuery.isLoading ? (
                <div className="space-y-4">
                  <div className="flex items-center justify-between mb-4">
                    <Skeleton className="h-8 w-8" />
                    <Skeleton className="h-6 w-32" />
                    <Skeleton className="h-8 w-8" />
                  </div>
                  <div className="grid grid-cols-7 gap-1">
                    {Array.from({ length: 35 }).map((_, i) => (
                      <Skeleton key={i} className="h-10 w-full rounded-md" />
                    ))}
                  </div>
                </div>
              ) : (
                <OutfitCalendar
                  year={monthRef.year}
                  month={monthRef.month}
                  suggestions={suggestions}
                  wornDates={wornDates}
                  selectedDate={selectedDate ? parseDateString(selectedDate) : null}
                  onSelectDate={(d: Date) => setSelectedDate(formatDateKey(d))}
                  onMonthChange={handleMonthChange}
                />
              )}
            </CardContent>
          </Card>

          <div className="space-y-4">
            {wornFailed && <p role="alert" className="text-sm text-destructive">{t('calendar.wornError')}</p>}
            {suggestedFailed && <p role="alert" className="text-sm text-destructive">{t('calendar.suggestedError')}</p>}
            {calendarLoading ? (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {Array.from({ length: 4 }).map((_, i) => (
                  <Skeleton key={i} className="aspect-[5/4] rounded-lg" />
                ))}
              </div>
            ) : selectedDate && calendarCards.length === 0 && complete ? (
              <div className="flex flex-col items-center justify-center py-8 px-4 text-center">
                <CalendarDays className="h-8 w-8 text-muted-foreground mb-2" />
                <p className="text-sm text-muted-foreground">
                  {t('calendar.noOutfitsOnDay')}
                </p>
              </div>
            ) : (
              <>
                {suggestedLoading && <Skeleton className="h-6 w-32" />}
                {selectedDate && (
                  <div className="border-b pb-3">
                    <h2 className="text-lg font-semibold">
                      {formatShortDate(selectedDate, locale)}
                    </h2>
                    {complete && (
                      <p className="text-sm text-muted-foreground">
                        {t('calendar.outfitCount', { count: calendarCards.length })}
                      </p>
                    )}
                  </div>
                )}
                {!selectedDate && !wornFailed && (
                  <p className="text-sm text-muted-foreground">
                    {t('calendar.monthlyCount', { count: calendarCards.length })}
                  </p>
                )}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {calendarCards.map(({ key, outfit }) => (
                    <OutfitCard key={key} outfit={outfit} showRating />
                  ))}
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {selectMode && canSelect && (
        <BulkActionToolbar
          selection={selection}
          totalItems={total}
          pageItems={outfits.length}
          onSelectAll={handleSelectPage}
          onSelectAllMatching={handleSelectAllMatching}
          onClear={handleClearSelection}
          onDelete={handleBulkDelete}
          isDeleting={deleting}
          variant="outfits"
        />
      )}
    </div>
  );
}

export default function OutfitsPage() {
  return (
    <Suspense
      fallback={
        <div className="space-y-6">
          <Skeleton className="h-10 w-48" />
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {Array.from({ length: 6 }).map((_, i) => (
              <Skeleton key={i} className="aspect-[5/4] rounded-lg" />
            ))}
          </div>
        </div>
      }
    >
      <OutfitsPageContent />
    </Suspense>
  );
}
