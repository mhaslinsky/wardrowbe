'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { addMonths } from 'date-fns';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { ActionBar } from '@/components/look/action-bar';
import { ScreenTitle } from '@/components/look/screen-title';
import { OutfitCalendar } from '@/components/outfit-calendar';
import { Skeleton } from '@/components/ui/skeleton';
import { cardOutfit } from '@/lib/hooks/use-day-outfits';
import { useUserToday } from '@/lib/hooks/use-user';
import { isWornSuggestion, useSuggestionCards, useSuggestionsBetween, useWearsBetween } from '@/lib/hooks/use-wears';
import { isPairingSuggestion } from '@/lib/outfits/calendar-indicators';
import { formatDate, formatDateKey, parseDateString } from '@/lib/utils';
import { DayOutfit, MostWorn, type DayEntry } from './day-panel';
import { mostWorn } from './month-data';

export function MonthView() {
  const t = useTranslations('history');
  const calendar = useTranslations('outfits.calendar');
  const locale = useLocale();
  const router = useRouter();
  const params = useSearchParams();
  const todayKey = useUserToday()();

  const asked = /^\d{4}-(0[1-9]|1[0-2])$/.test(params.get('month') ?? '') ? params.get('month')! : todayKey.slice(0, 7);
  const [year, month] = asked.split('-').map(Number);
  const first = new Date(year, month - 1, 1);
  const from = formatDateKey(first);
  const to = formatDateKey(new Date(year, month, 0));
  const askedDay = params.get('day') ?? '';
  const day = /^\d{4}-\d{2}-\d{2}$/.test(askedDay) && askedDay >= from && askedDay <= to ? askedDay : null;

  const wearsQuery = useWearsBetween(from, to);
  const suggestionsQuery = useSuggestionsBetween(from, to);
  const cardsQuery = useSuggestionCards(day ?? '', !!day);
  const wears = wearsQuery.data ?? [];

  const go = (nextMonth: string, nextDay: string | null) =>
    router.push(`/dashboard/history?month=${nextMonth}${nextDay ? `&day=${nextDay}` : ''}`, { scroll: false });
  const beside = (delta: number) => addMonths(first, delta);
  const shift = (delta: number) => go(formatDateKey(beside(delta)).slice(0, 7), null);
  const monthName = (date: Date) => formatDate(date, locale, { month: 'long' });
  const title = year === Number(todayKey.slice(0, 4))
    ? monthName(first)
    : formatDate(first, locale, { month: 'long', year: 'numeric' });

  const dayWears = day ? wears.filter((wear) => wear.local_date === day) : [];
  const entries: DayEntry[] = day ? [
    ...dayWears.map((wear) => ({ key: wear.wear_id, outfit: wear.outfit, rating: wear.outfit.feedback?.rating ?? null })),
    ...(cardsQuery.data ?? [])
      .filter((row) => row.suggested_for === day && !isPairingSuggestion(row) && !isWornSuggestion(row, dayWears))
      .map((row) => ({
        key: row.id,
        outfit: cardOutfit(row),
        rating: row.outfit_rating,
        planned: calendar(row.origin === 'scheduled' ? 'legendScheduled' : 'legendOnDemand'),
      })),
  ] : [];

  const loading = wearsQuery.isLoading || suggestionsQuery.isLoading || (!!day && cardsQuery.isLoading);
  const wornFailed = wearsQuery.isError;
  const suggestedFailed = suggestionsQuery.isError || (!!day && cardsQuery.isError);
  const repeated = mostWorn(wears);
  const arrow = 'hidden size-11 items-center justify-center lg:flex';

  return (
    <div className="mx-auto max-w-6xl">
      <ScreenTitle
        className="justify-between [&_h1]:text-display max-[399px]:[&_h1]:text-[34px]"
        titles={[{ label: title }]}
        action={
          <div className="flex items-center gap-3">
            {wearsQuery.data && <span>{t('outfitCount', { count: wears.length })}</span>}
            <button type="button" className={arrow} aria-label={t('month.previous')} onClick={() => shift(-1)}>
              <ChevronLeft aria-hidden="true" className="size-5" />
            </button>
            <button type="button" className={arrow} aria-label={t('month.next')} onClick={() => shift(1)}>
              <ChevronRight aria-hidden="true" className="size-5" />
            </button>
          </div>
        }
      />
      <div className="lg:grid lg:grid-cols-[minmax(0,1fr)_24rem] lg:items-start lg:gap-8">
        <div className="-mx-4 mt-3 sm:mx-0">
          <OutfitCalendar
            year={year}
            month={month}
            wears={wears}
            suggestions={suggestionsQuery.data ?? []}
            selectedDay={day}
            onSelectDay={(picked) => go(asked, picked === day ? null : picked)}
          />
          <Link href="/dashboard/history?view=list" className="ml-auto flex min-h-11 w-fit min-w-11 items-center justify-center px-4 font-title text-action uppercase text-muted-foreground">
            {t('month.list')}
          </Link>
        </div>
        {/* A fixed height, so that nothing above moves when what is in it changes. */}
        <div data-month-space className="h-[164px] lg:h-auto">
          <div aria-live="polite" className="fixed inset-x-0 bottom-[var(--dock)] z-30 h-[164px] overflow-y-auto bg-background lg:static lg:mt-3 lg:h-auto lg:overflow-visible">
            {wornFailed && <p role="alert" className="px-4 py-2 text-sm text-destructive">{calendar('wornError')}</p>}
            {suggestedFailed && <p role="alert" className="px-4 py-2 text-sm text-destructive">{calendar('suggestedError')}</p>}
            {loading ? (
              <Skeleton className="m-4 h-28" />
            ) : day ? (
              entries.length ? (
                <ul>{entries.map((entry) => <DayOutfit key={entry.key} day={day} entry={entry} />)}</ul>
              ) : !wornFailed && !suggestedFailed && (
                <div className="px-4 py-3">
                  <p className="text-xs text-muted-foreground">
                    {formatDate(parseDateString(day), locale, { weekday: 'long', month: 'short', day: 'numeric' })}
                  </p>
                  <p className="text-xl font-semibold">{t('month.nothing')}</p>
                </div>
              )
            ) : repeated.length ? (
              <MostWorn items={repeated} />
            ) : wearsQuery.data && !wears.length && (
              <p className="px-4 py-3 text-muted-foreground">{t('month.empty')}</p>
            )}
          </div>
        </div>
      </div>
      <ActionBar
        className="lg:hidden"
        first={{ label: monthName(beside(-1)), onClick: () => shift(-1) }}
        second={{ label: monthName(beside(1)), onClick: () => shift(1) }}
      />
    </div>
  );
}
