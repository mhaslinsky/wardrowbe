'use client';

import Link from 'next/link';
import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { SwapPicker } from '@/components/day-outfits';
import { ActionBar } from '@/components/look/action-bar';
import { OutfitStage } from '@/components/look/outfit-stage';
import { PHOTO_TEXT } from '@/components/look/photo-tone';
import { PieceCaption } from '@/components/look/piece-caption';
import { shiftDay, WeekStrip } from '@/components/look/week-strip';
import { OutfitCardRating } from '@/components/outfits/outfit-card-rating';
import { UndoWearActions } from '@/components/undo-wear-actions';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { api } from '@/lib/api';
import { invalidateOutfitViews } from '@/lib/hooks/cache-invalidation';
import { queryKeys } from '@/lib/hooks/query-keys';
import { loggedOutfitName, useDaySuggestions, useDismissDaySuggestion, useGenerateDayOptions, useLogDayWear } from '@/lib/hooks/use-day-outfits';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { usePreferences } from '@/lib/hooks/use-preferences';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { useTypeLabel, useWeatherConditionLabel } from '@/lib/hooks/use-translated-constants';
import { useUserProfile, useUserToday } from '@/lib/hooks/use-user';
import { useWearsBetween } from '@/lib/hooks/use-wears';
import { useWeather } from '@/lib/hooks/use-weather';
import { displayValue, type TempUnit } from '@/lib/temperature';
import { cn } from '@/lib/utils';

const LINK = 'flex min-h-11 items-center font-title text-action uppercase underline underline-offset-4';

function useUndoNotToday() {
  useSetTokenIfAvailable();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (suggestionId: string) => api.post(`/suggestions/${suggestionId}/not-today/undo`),
    onSettled: () => {
      invalidateOutfitViews(queryClient);
      queryClient.invalidateQueries({ queryKey: queryKeys.learning.all });
    },
  });
}

function Degrees() {
  const t = useTranslations('dashboard.today');
  const conditionLabel = useWeatherConditionLabel();
  const { data: weather, isError } = useWeather();
  const { data: preferences } = usePreferences();
  const unit: TempUnit = preferences?.temperature_unit === 'fahrenheit' ? 'fahrenheit' : 'celsius';
  const degrees = (celsius: number) => `${displayValue(celsius, unit)}°`;

  return (
    <div className="pointer-events-none absolute inset-x-0 top-0 flex items-start justify-between gap-3 p-3">
      {weather ? (
        <>
          <p className={PHOTO_TEXT.tl}>
            <span className="block font-title text-display">{degrees(weather.temperature)}</span>
            <span className="block text-label uppercase">{t('now')}<br />{conditionLabel(weather.condition)}</span>
          </p>
          {weather.temp_max != null && (
            <p className={`ml-auto text-right ${PHOTO_TEXT.tr}`}>
              <span className="block font-title text-display">{degrees(weather.temp_max)}</span>
              <span className="block text-label uppercase">{t('high')}</span>
            </p>
          )}
        </>
      ) : isError ? (
        <Link href="/dashboard/settings" className={`pointer-events-auto ${LINK} ${PHOTO_TEXT.tl}`}>{t('setLocation')}</Link>
      ) : null}
    </div>
  );
}

function Pieces({ outfit }: { outfit: Outfit }) {
  const t = useTranslations('dashboard.today');
  const cards = useTranslations('outfits.cards');
  const typeLabel = useTypeLabel();
  return (
    <section id="pieces" aria-label={t('pieces')}>
      <ul className="grid grid-cols-3 gap-y-3">
        {outfit.items.map((item) => {
          const source = item.thumbnail_url || item.image_url;
          return (
            <li key={item.id} className="min-w-0">
              <Link href={`/dashboard/wardrobe?item=${item.id}`} className="block min-h-11">
                <span className="block h-32 bg-plate p-2">
                  {source && (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={source} alt="" className="h-full w-full object-contain" />
                  )}
                </span>
                <PieceCaption className="px-2 pt-1" name={item.name || typeLabel(item.type)} brand={item.needs_wash ? cards('wash') : null} />
              </Link>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export function Today() {
  const t = useTranslations('dashboard.today');
  const day = useTranslations('outfits.day');
  const common = useTranslations('common');
  const titleOf = useOutfitTitle();
  const { data: profile } = useUserProfile();
  const today = useUserToday()();
  const { data: preferences } = usePreferences();
  const wears = useWearsBetween(shiftDay(today, -6), today, !!profile);
  const suggestions = useDaySuggestions(today, !!profile);
  const wear = useLogDayWear();
  const dismiss = useDismissDaySuggestion();
  const undoNotToday = useUndoNotToday();
  const generate = useGenerateDayOptions();
  const [notice, setNotice] = useState('');
  const [setAside, setSetAside] = useState<string | null>(null);
  const [swapping, setSwapping] = useState(false);
  const [confirmingNever, setConfirmingNever] = useState(false);

  const worn = (wears.data ?? []).filter((entry) => entry.local_date === today);
  const open = worn.length ? [] : suggestions.data ?? [];
  const [current, next] = open;
  const outfit: (Outfit & { rating?: number | null }) | undefined = worn[0]?.outfit ?? current?.outfit;
  const loading = !profile || wears.isLoading || suggestions.isLoading;
  const failed = wears.isError || suggestions.isError;
  const busy = wear.isPending || dismiss.isPending || undoNotToday.isPending || generate.isPending;

  const topLine = !!(notice || setAside || worn.length);

  const clear = () => {
    setNotice('');
    setSetAside(null);
  };

  const logWear = async (itemIds?: string[]) => {
    if (!current || busy) return;
    clear();
    try {
      await wear.mutateAsync({ outfitId: current.outfit.id, date: today, suggestionId: current.suggestionId, itemIds });
      setSwapping(false);
      setNotice(day('logged'));
    } catch (error) {
      setSwapping(false);
      const name = await loggedOutfitName(error).catch(() => null);
      setNotice(name ? day('alreadyLogged', { name }) : day('failed'));
    }
  };

  const setOutfitAside = async (action: 'not-today' | 'never') => {
    if (!current || busy) return;
    const { suggestionId } = current;
    clear();
    setConfirmingNever(false);
    try {
      await dismiss.mutateAsync({ suggestionId, action });
      if (action === 'not-today') setSetAside(suggestionId);
    } catch {
      setNotice(day('failed'));
    }
  };

  const bringBack = async (suggestionId: string) => {
    clear();
    try {
      await undoNotToday.mutateAsync(suggestionId);
    } catch {
      setSetAside(suggestionId);
      setNotice(day('failed'));
    }
  };

  return (
    <div className="-mx-4 -mt-[calc(1.5rem+env(safe-area-inset-top))] pt-[env(safe-area-inset-top)] sm:-mx-6 lg:-mt-6 xl:-mx-10">
      <WeekStrip today={today} wears={wears.data ?? []} />

      {topLine && (
        <div className="flex min-h-11 flex-wrap items-center justify-between gap-x-3 px-4">
          <p role="status" className="text-text">{notice || (setAside ? t('setAside') : '')}</p>
          {setAside && (
            <Button variant="outline" className="min-h-11" disabled={busy} onClick={() => bringBack(setAside)}>{day('undo')}</Button>
          )}
          {worn.map((entry) => (
            <div key={entry.wear_id} className="ml-auto flex items-center gap-3 [&_button]:min-h-11">
              {worn.length > 1 && <span className="text-text">{titleOf(entry.outfit)}</span>}
              <UndoWearActions outfit={entry.outfit} wearId={entry.wear_id} date={today} choices={[]} canReplace={false} disabled={busy} onNotice={(message) => { setSetAside(null); setNotice(message); }} />
            </div>
          ))}
        </div>
      )}

      {loading ? (
        <p role="status" className="p-4">{common('loading')}</p>
      ) : failed ? (
        <p role="alert" className="p-4">{day('failed')}</p>
      ) : (
        <div className="lg:flex lg:items-start lg:gap-6">
          {outfit ? (
            <OutfitStage
              className={cn(
                'min-h-[26rem] lg:h-[calc(100dvh-14rem)] lg:w-[calc(max(26rem,100dvh-14rem)*var(--picture,0.667))] lg:max-w-[60%] lg:shrink-0',
                // The line above takes its height from the picture, so the name stays above the action bar.
                topLine ? 'h-[calc(100dvh-var(--dock)-9.75rem)]' : 'h-[calc(100dvh-var(--dock)-7rem)]',
              )}
              current={{ outfit, label: worn.length ? t('wearing') : t('position', { count: open.length }) }}
              next={next && { outfit: next.outfit, label: '' }}
              weather={<Degrees />}
              onSwap={worn.length ? undefined : () => setSwapping(true)}
              disabled={busy}
            />
          ) : (
            <section className="relative flex min-h-[26rem] flex-col items-center justify-center gap-4 bg-plate px-4 text-center text-photo-ink lg:h-[calc(100dvh-14rem)] lg:w-[calc(max(26rem,100dvh-14rem)*var(--picture,0.667))] lg:max-w-[60%] lg:shrink-0">
              <Degrees />
              <h1 className="text-title uppercase">{t('nothing')}</h1>
              <Button className="min-h-11" disabled={busy} onClick={() => generate.mutate({ date: today, occasion: preferences?.default_occasion || 'casual' })}>
                {day('generate')}
              </Button>
              {generate.isPending && <p role="status">{common('loading')}</p>}
              {generate.isError && <p role="alert">{day('generateFailed')}</p>}
            </section>
          )}

          <div className="grid min-w-0 flex-1 grid-cols-[1fr_auto] content-start gap-x-3 gap-y-4 px-4 pt-4">
            {current && (
              <ActionBar
                className="col-span-2 lg:static lg:border-b"
                first={{ label: day('notToday'), onClick: () => setOutfitAside('not-today'), disabled: busy }}
                second={{ label: t('wear'), onClick: () => logWear(), disabled: busy, main: true }}
              />
            )}
            {outfit && (
              <>
                <div className="col-span-2 flex flex-wrap items-center gap-3 lg:col-span-1">
                  {current && (
                    <Button variant="outline" className="min-h-11" disabled={busy} onClick={() => setSwapping(true)}>{day('swap')}</Button>
                  )}
                  <div className="[&_button]:min-h-11">
                    <OutfitCardRating key={outfit.id} outfitId={outfit.id} rating={outfit.rating !== undefined ? outfit.rating : outfit.feedback?.rating ?? null} />
                  </div>
                </div>
                <div className="col-span-2"><Pieces outfit={outfit} /></div>
              </>
            )}
            <Link href="/dashboard/suggest" className={`col-span-2 justify-self-start ${LINK}`}>{t('anotherIdea')}</Link>
            {current && (
              /* Last on a phone; on a computer it shares the row of Swap and Rate. */
              <div className="col-span-2 lg:col-span-1 lg:col-start-2 lg:row-start-2 lg:justify-self-end">
                <Button variant="ghost" className="min-h-11 text-muted-foreground" disabled={busy} onClick={() => setConfirmingNever(true)}>{day('never')}</Button>
              </div>
            )}
          </div>
        </div>
      )}

      <Dialog open={swapping && !!current} onOpenChange={setSwapping}>
        <DialogContent aria-describedby={undefined}>
          <DialogHeader><DialogTitle>{day('swap')}</DialogTitle></DialogHeader>
          {swapping && current && <SwapPicker key={current.outfit.id} outfit={current.outfit} onConfirm={(ids) => logWear(ids)} />}
        </DialogContent>
      </Dialog>
      <Dialog open={confirmingNever && !!current} onOpenChange={setConfirmingNever}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t('neverTitle')}</DialogTitle>
            <DialogDescription>{t('neverText')}</DialogDescription>
          </DialogHeader>
          <div className="flex justify-end gap-2">
            <Button variant="outline" className="min-h-11" onClick={() => setConfirmingNever(false)}>{common('cancel')}</Button>
            <Button variant="destructive" className="min-h-11" disabled={busy} onClick={() => setOutfitAside('never')}>{day('never')}</Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
