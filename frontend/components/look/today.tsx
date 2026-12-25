'use client';

import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import { useTranslations } from 'next-intl';
import { Undo2 } from 'lucide-react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { clothesClass } from '@/components/look/tile';
import { SwapPicker } from '@/components/swap-picker';
import { ActionBar } from '@/components/look/action-bar';
import { FreshOrWash } from '@/components/look/fresh-or-wash';
import { TILE_GAP } from '@/components/look/list-grid';
import { OutfitStage } from '@/components/look/outfit-stage';
import { PHOTO_TEXT } from '@/components/look/photo-tone';
import { PieceCaption } from '@/components/look/piece-caption';
import type { Side } from '@/components/look/use-flick';
import { useLookedAtAgain } from '@/components/look/use-looked-at-again';
import { shiftDay, WeekStrip } from '@/components/look/week-strip';
import { OutfitCardRating } from '@/components/outfits/outfit-card-rating';
import { UndoWearActions, WashedQuestion } from '@/components/undo-wear-actions';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { api, ApiError } from '@/lib/api';
import { invalidateOutfitViews } from '@/lib/hooks/cache-invalidation';
import { queryKeys } from '@/lib/hooks/query-keys';
import { loggedOutfitName, useDaySuggestions, useDismissDaySuggestion, useGenerateDayOptions, useLogDayWear, useUndoDayWear, type WashedItem } from '@/lib/hooks/use-day-outfits';
import { useLoggedWear } from '@/lib/hooks/use-logged-wear';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { usePreferences } from '@/lib/hooks/use-preferences';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { useTypeLabel, useWeatherConditionLabel } from '@/lib/hooks/use-translated-constants';
import { useUserProfile, useUserToday } from '@/lib/hooks/use-user';
import { useSuggestionCards, useWearsBetween } from '@/lib/hooks/use-wears';
import { useWeather } from '@/lib/hooks/use-weather';
import { LOCATION_ADDRESS } from '@/lib/places';
import { displayValue, type TempUnit } from '@/lib/temperature';
import { cn } from '@/lib/utils';

// A look keeps the day it was suggested for, however long it stays open.
type Look = NonNullable<ReturnType<typeof useDaySuggestions>['data']>[number] & { date: string };

// What Undo steps back through: the answers given by a flick or its buttons since the page was opened.
type Step =
  | { kind: 'not-today'; suggestionId: string }
  | { kind: 'wear'; outfitId: string; wearId: string };
type Answer = { id: string; side: Side };

// The lists an answer changes, whatever the day.
const LISTS = [queryKeys.daySuggestions.all, queryKeys.wears.range('', '').slice(0, 2)];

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
          <p data-words="tl" className={`relative ${PHOTO_TEXT.tl}`}>
            <span className="block font-title text-display">{degrees(weather.temperature)}</span>
            <span className="block text-label uppercase">{t('now')}<br />{conditionLabel(weather.condition)}</span>
          </p>
          {weather.temp_max != null && (
            <p data-words="tr" className={`relative ml-auto text-right ${PHOTO_TEXT.tr}`}>
              <span className="block font-title text-display">{degrees(weather.temp_max)}</span>
              <span className="block text-label uppercase">{t('high')}</span>
            </p>
          )}
        </>
      ) : isError ? (
        <Link data-words="tl" href={LOCATION_ADDRESS} className={`pointer-events-auto ${LINK} ${PHOTO_TEXT.tl}`}>{t('setLocation')}</Link>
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
      <ul className={cn('grid grid-cols-3 gap-y-3', TILE_GAP)}>
        {outfit.items.map((item) => {
          const source = item.thumbnail_url || item.image_url;
          return (
            <li key={item.id} className="min-w-0">
              <Link href={`/dashboard/wardrobe?item=${item.id}`} className="block min-h-11">
                <span className="block h-32 bg-plate p-2">
                  {source && (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={source} alt="" className={cn(clothesClass(source), 'h-full w-full object-contain')} />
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
  useLookedAtAgain();
  const t = useTranslations('dashboard.today');
  const day = useTranslations('outfits.day');
  const common = useTranslations('common');
  const titleOf = useOutfitTitle();
  const profile = useUserProfile();
  const getToday = useUserToday();
  const today = getToday();
  const { data: preferences } = usePreferences();
  // Without a profile the day is read in UTC, as everywhere else.
  const known = !!profile.data || profile.isError;
  const wears = useWearsBetween(shiftDay(today, -6), today, known);
  const suggestions = useDaySuggestions(today, known);
  const ahead = useSuggestionCards(shiftDay(today, 1), known, shiftDay(today, 2));
  const wear = useLogDayWear();
  const dismiss = useDismissDaySuggestion();
  const undoNotToday = useUndoNotToday();
  const undoWear = useUndoDayWear();
  const queryClient = useQueryClient();
  const generate = useGenerateDayOptions();
  const [notice, setNotice] = useState('');
  const { wear: loggedWear, logged } = useLoggedWear('/dashboard');
  const [steps, setSteps] = useState<Step[]>([]);
  const [flying, setFlying] = useState<Answer | null>(null);
  // A flick at the next outfit while the one before it is still being saved.
  const [queued, setQueued] = useState<Answer | null>(null);
  const [lean, setLean] = useState<Side | null>(null);
  // The questions keep the outfit they were opened for, whatever the list does meanwhile.
  const [swapFor, setSwapFor] = useState<Look | null>(null);
  const [neverFor, setNeverFor] = useState<Look | null>(null);
  // Answered, and still on screen until the list has been read again.
  const [answered, setAnswered] = useState<string | null>(null);
  const sending = useRef(false);
  // How often each list had been read when the last answer was accepted.
  const [answeredAt, setAnsweredAt] = useState<Map<string, number> | null>(null);
  const [washed, setWashed] = useState<WashedItem[]>([]);
  const root = useRef<HTMLDivElement>(null);
  const focusDue = useRef(false);
  const [settled, setSettled] = useState(0);

  const worn = (wears.data ?? []).filter((entry) => entry.local_date === today);
  const open = worn.length ? [] : suggestions.data ?? [];
  const [first, next] = open;
  const current: Look | undefined = first && { ...first, date: today };
  const outfit: (Outfit & { rating?: number | null }) | undefined = worn[0]?.outfit ?? current?.outfit;
  // A worn outfit needs no suggestions.
  const loading = !known || wears.isLoading || (suggestions.isLoading && !worn.length);
  // A later read that fails leaves what is already there.
  const noWears = wears.isError && !wears.data;
  const noSuggestions = suggestions.isError && !suggestions.data;
  const waiting = !!current && current.suggestionId === answered;
  const step: Step | undefined = steps[steps.length - 1];
  const listKeys = [queryKeys.daySuggestions.forDate(today), queryKeys.wears.range(shiftDay(today, -6), today)];
  // A list that did not exist at the answer has been read since if it has been read at all.
  const readSince = !!answeredAt && listKeys.every((queryKey) => {
    const list = queryClient.getQueryCache().find({ queryKey, exact: true });
    return !!list && list.state.dataUpdateCount > (answeredAt.get(list.queryHash) ?? 0);
  });
  // What is on screen is out of date after an answer, and Undo of a wear waits for the wears.
  const unread = (!!answeredAt && !readSince && (suggestions.isError || wears.isError)) || (step?.kind === 'wear' && wears.isError);
  const busy = waiting || unread || wear.isPending || dismiss.isPending || undoNotToday.isPending || undoWear.isPending || generate.isPending;
  const away = current && [flying, queued].find((answer) => answer?.id === current.suggestionId)?.side;

  // Undo of the last answer is in the bar, and of the outfit shown on its picture.
  const inBar = (entry: (typeof worn)[number]) => step?.kind === 'wear' && entry.wear_id === step.wearId;
  const wornAbove = worn.slice(1).filter((entry) => !inBar(entry));
  const dropStep = () => setSteps((all) => all.slice(0, -1));

  const stillOpen = open.some((look) => look.suggestionId === answered);
  useEffect(() => {
    if (answered && !stillOpen) {
      setAnswered(null);
      setFlying(null);
    }
  }, [answered, stillOpen]);

  // Joins a read that is already running.
  const readAgain = () => Promise.all([suggestions.refetch({ cancelRefetch: false }), wears.refetch({ cancelRefetch: false })]);
  // A read that began before the answer is dropped, so that only a later one can count.
  const answerAccepted = async () => {
    const cancelled = Promise.all(LISTS.map((queryKey) => queryClient.cancelQueries({ queryKey })));
    const lists = LISTS.flatMap((queryKey) => queryClient.getQueryCache().findAll({ queryKey }));
    setAnsweredAt(new Map(lists.map((list) => [list.queryHash, list.state.dataUpdateCount])));
    // Counted before waiting, so that no draw takes the lists from before the answer for read.
    await cancelled;
    // Every list on a screen, not only Today's, or one cancelled here would stay blank.
    LISTS.forEach((queryKey) => void queryClient.invalidateQueries({ queryKey }));
  };

  const topLine = !!(notice || wornAbove.length);

  // One request at a time: a second tap lands before the buttons have turned off.
  const once = async (send: () => Promise<void>) => {
    if (sending.current) return;
    sending.current = true;
    focusDue.current = true;
    setNotice('');
    try {
      await send();
    } finally {
      sending.current = false;
      setSettled((count) => count + 1);
    }
  };

  const logWear = (look: Look, itemIds?: string[]) => once(async () => {
    const date = getToday();
    if (!itemIds) setFlying({ id: look.suggestionId, side: 'yes' });
    try {
      // A suggestion is logged on its own day, so after midnight its pieces are logged as they are.
      const saved: { outfit_id?: string; id?: string; wear_id?: string | null } = await wear.mutateAsync(date === look.date
        ? { outfitId: look.outfit.id, date, suggestionId: look.suggestionId, itemIds }
        : { outfitId: look.outfit.id, date, itemIds: itemIds ?? look.outfit.items.map((item) => item.id) });
      setAnswered(look.suggestionId);
      void answerAccepted();
      const { wear_id: wearId } = saved;
      logged(saved, date);
      if (!itemIds && wearId) setSteps((all) => [...all, { kind: 'wear', wearId, outfitId: saved.outfit_id ?? saved.id ?? look.outfit.id }]);
      setSwapFor(null);
      setNotice(day('logged'));
    } catch (error) {
      setFlying(null);
      setSwapFor(null);
      const name = await loggedOutfitName(error).catch(() => null);
      setNotice(name ? day('alreadyLogged', { name }) : day('failed'));
    }
  });

  const setOutfitAside = (look: Look, action: 'not-today' | 'never') => once(async () => {
    setNeverFor(null);
    if (action === 'not-today') setFlying({ id: look.suggestionId, side: 'no' });
    try {
      await dismiss.mutateAsync({ suggestionId: look.suggestionId, action });
      setAnswered(look.suggestionId);
      void answerAccepted();
      if (action === 'not-today') {
        setSteps((all) => [...all, { kind: 'not-today', suggestionId: look.suggestionId }]);
        setNotice(t('setAside'));
      }
    } catch {
      setFlying(null);
      setNotice(day('failed'));
    }
  });

  const takenBack = () => {
    dropStep();
    setWashed([]);
    setAnswered(null);
    setFlying(null);
    void answerAccepted();
  };

  const stepBack = (last: Step, washedItemIds?: string[]) => once(async () => {
    try {
      if (last.kind === 'not-today') {
        await undoNotToday.mutateAsync(last.suggestionId);
        takenBack();
        // A worn outfit hides the suggestions.
        if (worn.length) setNotice(t('backUnderWorn'));
        return;
      }
      const result = await undoWear.mutateAsync({ outfitId: last.outfitId, wearId: last.wearId, washedItemIds });
      if ('washedItems' in result) {
        setWashed(result.washedItems);
        return;
      }
      takenBack();
      setNotice(result.learning_stale ? day('learningStale') : day('undone'));
    } catch (error) {
      // A wear is gone only when the server cannot find it; Not today also closes with its day.
      const gone = error instanceof ApiError && (error.status === 404 || (last.kind === 'not-today' && error.status === 409));
      setWashed([]);
      if (gone) dropStep();
      setNotice(gone ? t('undoGone') : day('failed'));
    }
  });

  const answer = (look: Look, side: Side) => (side === 'no' ? setOutfitAside(look, 'not-today') : logWear(look));

  // One path for the drag, the arrows and the buttons: `id` is the outfit the person saw.
  const flick = (side: Side, id: string) => {
    if (current?.suggestionId === id) {
      if (!busy) void answer(current, side);
    } else if (next?.suggestionId === id && flying?.id === current?.suggestionId && flying?.side === 'no') {
      setQueued({ id, side });
    }
  };

  // The one place that decides where the focus goes after an answer, once the lists are read and no
  // question is open: it is placed then or not at all, and never on a picture that is out of sight.
  const reading = suggestions.isFetching || wears.isFetching;
  useEffect(() => {
    if (!focusDue.current || busy || reading || (answeredAt && !readSince) || sending.current || document.querySelector('[role="dialog"][data-state="open"]')) return;
    const focused = document.activeElement;
    const lost = !focused || focused === document.body || !focused.isConnected
      || (focused as HTMLButtonElement).disabled || !!focused.closest('[role="dialog"]');
    focusDue.current = false;
    if (!lost) return;
    const find = (selector: string) => root.current?.querySelector<HTMLElement>(selector);
    const picture = find('[data-picture]');
    const box = picture?.getBoundingClientRect();
    // Arrows on a focused picture answer, so it must be one the person can see.
    const place = box
      ? (box.bottom >= 0 && box.top < window.innerHeight ? picture : null)
      : find('[data-action-bar] button:enabled') ?? find('[data-generate]:enabled');
    place?.focus({ preventScroll: true });
  }, [busy, reading, settled, washed, answeredAt, readSince, notice]);

  // The queued flick answers only the outfit it was made on. Every draw looks at it.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!queued) return;
    if (unread) setQueued(null);
    else if (current?.suggestionId === queued.id) {
      if (busy || sending.current) return;
      setQueued(null);
      void answer(current, queued.side);
    } else if (!flying) setQueued(null);
  });

  const retry = (read: () => unknown) => (
    <div role="alert" className="flex items-center gap-3 px-4">
      <p>{t('notRefreshed')}</p>
      <Button variant="outline" className="min-h-11" onClick={() => read()}>{common('tryAgain')}</Button>
    </div>
  );

  const undoOf = (entry: (typeof worn)[number], undoClassName?: string) => (
    <UndoWearActions key={entry.wear_id} outfit={entry.outfit} wearId={entry.wear_id} date={today} choices={[]} canReplace={false} undoClassName={undoClassName} disabled={busy} onNotice={(message) => { if (message && message !== day('failed')) focusDue.current = true; setNotice(message); }} />
  );

  const bar = (current || step) && (
    <ActionBar
      flicked
      className="col-span-2 lg:static lg:border-b"
      first={{ label: day('notToday'), of: current?.suggestionId, onClick: () => current && flick('no', current.suggestionId), disabled: busy || !current, main: lean === 'no' }}
      middle={step && {
        label: <><Undo2 aria-hidden="true" className="h-4 w-4" />{day('undo')}</>,
        of: step.kind === 'wear' ? step.wearId : step.suggestionId,
        onClick: () => stepBack(step),
        disabled: busy,
        accent: true,
      }}
      second={{ label: worn.length ? t('wearing') : t('wear'), of: current?.suggestionId, onClick: () => current && flick('yes', current.suggestionId), disabled: busy || !current, main: lean !== 'no' }}
    />
  );

  return (
    <div ref={root} className="-mx-4 -mt-[calc(1.5rem+env(safe-area-inset-top))] pt-[env(safe-area-inset-top)] sm:-mx-6 lg:-mt-6 xl:-mx-10">
      <WeekStrip today={today} wears={wears.data ?? []} ahead={ahead.data ?? []} />

      {topLine && (
        <div className="flex min-h-11 flex-wrap items-center justify-between gap-x-3 px-4">
          <p role="status" className="text-text">{notice}</p>
          {wornAbove.map((entry) => (
            <div key={entry.wear_id} className="flex grow items-center justify-between gap-3 [&_button]:min-h-11">
              <span className="text-text">{titleOf(entry.outfit)}</span>
              {undoOf(entry)}
            </div>
          ))}
        </div>
      )}

      {!loading && unread ? retry(readAgain) : !loading && noWears && retry(wears.refetch)}

      {loading ? (
        <p role="status" className="p-4">{common('loading')}</p>
      ) : noSuggestions && !outfit ? (
        <>
          {!unread && retry(suggestions.refetch)}
          {bar}
        </>
      ) : (
        <div className="flex flex-col lg:flex-row lg:flex-wrap lg:items-start lg:gap-x-6">
          {outfit ? (
            <OutfitStage
              className={cn(
                'mx-auto h-[min(var(--room),calc(100vw/var(--picture,0.01)))] min-h-[26rem] w-[min(100%,max(17rem,calc(max(26rem,var(--room))*var(--picture,100))))] lg:mx-0 lg:h-[calc(100dvh-14rem)] lg:w-[calc(max(26rem,100dvh-14rem)*var(--picture,0.667))] lg:max-w-[60%] lg:shrink-0',
                // The box takes the picture's shape, so none of it is cut off; pieces fill the room there is.
                // The line above takes its height from the picture, so the name stays above the action bar.
                topLine ? '[--room:calc(100dvh-var(--dock)-9.75rem)]' : '[--room:calc(100dvh-var(--dock)-7rem)]',
              )}
              current={{ id: current?.suggestionId, outfit, label: worn.length ? t('wearing') : t(!first?.isPlan ? 'position' : next ? 'plannedOf' : 'planned', { count: open.length }) }}
              next={next && { id: next.suggestionId, outfit: next.outfit, label: '' }}
              onFlick={current ? flick : undefined}
              onLean={setLean}
              away={away}
              queued={next && queued?.id === next.suggestionId ? queued.side : undefined}
              weather={<Degrees />}
              undo={worn[0] && !inBar(worn[0]) ? undoOf(worn[0], 'flex min-h-11 items-end text-label uppercase underline underline-offset-4') : undefined}
              onSwap={current ? () => setSwapFor(current) : undefined}
              disabled={busy}
            />
          ) : (
            <section className="relative flex min-h-[26rem] flex-col items-center justify-center gap-4 bg-plate px-4 text-center text-plate-foreground dark:[&_[data-words]]:text-plate-foreground dark:[&_[data-words]]:[text-shadow:none] lg:h-[calc(100dvh-14rem)] lg:w-[calc(max(26rem,100dvh-14rem)*var(--picture,0.667))] lg:max-w-[60%] lg:shrink-0">
              <Degrees />
              <h1 className="text-title uppercase">{t('nothing')}</h1>
              <Button data-generate className="min-h-11" disabled={busy} onClick={() => generate.mutate({ date: getToday(), occasion: preferences?.default_occasion || 'casual' })}>
                {day('generate')}
              </Button>
              {generate.isPending && <p role="status">{common('loading')}</p>}
              {generate.isError && <p role="alert">{day('generateFailed')}</p>}
            </section>
          )}

          {/* Drawn above the picture, and after it for Tab, as the focus lands on the picture. */}
          <FreshOrWash wear={loggedWear} className="order-first px-4 pb-3 lg:basis-full" />
          <div className="grid min-w-0 flex-1 grid-cols-[1fr_auto] content-start gap-x-3 gap-y-4 px-4 pt-4">
            {bar}
            {outfit && (
              <>
                <div className="col-span-2 flex flex-wrap items-center gap-3 lg:col-span-1">
                  {current && (
                    <Button variant="outline" className="min-h-11" disabled={busy} onClick={() => setSwapFor(current)}>{day('swap')}</Button>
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
                <Button variant="ghost" className="min-h-11 text-muted-foreground" disabled={busy} onClick={() => setNeverFor(current)}>{day('never')}</Button>
              </div>
            )}
          </div>
        </div>
      )}

      {step?.kind === 'wear' && washed.length > 0 && (
        <WashedQuestion items={washed} disabled={busy} pending={undoWear.isPending} onConfirm={(ids) => stepBack(step, ids)} onClose={() => setWashed([])} />
      )}
      <Dialog open={!!swapFor} onOpenChange={(open) => { if (!open) setSwapFor(null); }}>
        <DialogContent aria-describedby={undefined}>
          <DialogHeader><DialogTitle>{day('swap')}</DialogTitle></DialogHeader>
          {swapFor && <SwapPicker key={swapFor.outfit.id} outfit={swapFor.outfit} onConfirm={(ids) => logWear(swapFor, ids)} />}
        </DialogContent>
      </Dialog>
      <Dialog open={!!neverFor} onOpenChange={(open) => { if (!open) setNeverFor(null); }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t('neverTitle')}</DialogTitle>
            <DialogDescription>{t('neverText')}</DialogDescription>
          </DialogHeader>
          {neverFor && <p className="font-semibold">{titleOf(neverFor.outfit)}</p>}
          <div className="flex justify-end gap-2">
            <Button variant="outline" className="min-h-11" onClick={() => setNeverFor(null)}>{common('cancel')}</Button>
            <Button variant="destructive" className="min-h-11" disabled={dismiss.isPending} onClick={() => neverFor && setOutfitAside(neverFor, 'never')}>{day('never')}</Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
