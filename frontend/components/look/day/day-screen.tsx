'use client';

import { useRouter } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';
import { CalendarCheck, MoreHorizontal } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { FreshOrWash } from '@/components/look/fresh-or-wash';
import { GridLoading, LIST_BLEED, listColumns } from '@/components/look/list-grid';
import { OutfitTile } from '@/components/look/outfits/outfit-tile';
import { rememberedAcross } from '@/components/look/outfits/use-outfits-view';
import { DAY_BUTTON, DayHeading, DayNotice } from '@/components/look/plan/day-heading';
import { isDay } from '@/components/look/plan/plan-day';
import { PLAN_HEADING } from '@/components/look/plan/styles';
import { useDayOptions, type Asking } from '@/components/look/plan/use-day-options';
import { usePlanProblem } from '@/components/look/plan/use-plan-problem';
import { YourOutfits } from '@/components/look/plan/your-outfits';
import { ReadAgain } from '@/components/look/read-again';
import { useAddressQuery } from '@/components/look/use-address-query';
import { useLookedAtAgain } from '@/components/look/use-looked-at-again';
import { shiftDay } from '@/components/look/week-strip';
import { WordRow } from '@/components/look/word-row';
import { RejectNoteDialog } from '@/components/reject-note-dialog';
import { Button } from '@/components/ui/button';
import { loggedOutfitName, useDismissDaySuggestion, useLogDayWear, usePlanOutfit } from '@/lib/hooks/use-day-outfits';
import { useItem } from '@/lib/hooks/use-items';
import { useLoggedWear } from '@/lib/hooks/use-logged-wear';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { usePreferences } from '@/lib/hooks/use-preferences';
import { useUserProfile, useUserToday } from '@/lib/hooks/use-user';
import { useWearsBetween } from '@/lib/hooks/use-wears';
import { cn, formatShortDate } from '@/lib/utils';
import { Ask, requestFor, type Wish } from './ask';
import { LookSheet, type DayLook, type Dismissal } from './look-sheet';
import { PastOutfits } from './past-outfits';
import { Worn } from './worn';

const asWritten = (query: string) => query;

export function DayScreen() {
  useLookedAtAgain();
  const t = useTranslations('suggest');
  const words = useTranslations('outfits.day');
  const plans = useTranslations('outfits.plan');
  const to = useTranslations('outfits');
  const common = useTranslations('common');
  const locale = useLocale();
  const router = useRouter();
  const titleOf = useOutfitTitle();
  const { data: profile } = useUserProfile();
  const { data: preferences } = usePreferences();
  const today = useUserToday()();
  const tomorrow = shiftDay(today, 1);
  const ready = !!profile;

  const [query, changeQuery] = useAddressQuery('/dashboard/suggest', asWritten);
  const params = new URLSearchParams(query);
  const askedDay = params.get('date');
  const day = isDay(askedDay) && askedDay <= tomorrow ? askedDay : today;
  const goTo = (next: string) => changeQuery((address) => {
    if (next === today) address.delete('date');
    else address.set('date', next);
  });

  const { data: linkedPiece } = useItem(params.get('item') ?? '');
  const [changed, setChanged] = useState<Partial<Wish>>({});
  const wish: Wish = {
    occasion: preferences?.default_occasion || 'casual',
    piece: linkedPiece ?? null,
    weather: null,
    ...changed,
  };

  const wears = useWearsBetween(day, day);
  const worn = wears.data ?? [];
  const logged = worn.length > 0;
  const dayOptions = useDayOptions(day, ready && day >= today);
  const { suggestions, planned, full, asking } = dayOptions;
  // An earlier plan left open by Build is no suggestion for a day ahead.
  const looks = dayOptions.open.filter((look) => day === today || !look.isPlan || look === planned);

  const wear = useLogDayWear();
  const { wears: loggedWears, logged: wearLogged } = useLoggedWear('/dashboard/suggest');
  const loggedWear = loggedWears.find((one) => one.day === day) ?? null;
  const plan = usePlanOutfit();
  const planProblem = usePlanProblem();
  const dismiss = useDismissDaySuggestion();
  const [across] = useState(rememberedAcross);
  const [notice, setNotice] = useState({ day, text: '' });
  const [busyDays, setBusyDays] = useState<string[]>([]);
  const busy = busyDays.includes(day);
  const [opened, setSheet] = useState<{ day: string; look: DayLook } | null>(null);
  const sheet = opened?.day === day ? opened.look : null;
  const [dismissing, setDismissing] = useState<{ suggestionId: string; action: Dismissal; error?: string } | null>(null);
  const [list, setList] = useState('yours');
  // A second tap lands before the buttons have been drawn again.
  const sending = useRef(new Set<string>());
  // The days whose options were asked for here: once all of them are turned down, more are fetched.
  const askedFor = useRef(new Set<string>());
  const shownDay = useRef(day);
  useEffect(() => {
    shownDay.current = day;
    return () => { shownDay.current = ''; };
  }, [day]);

  const dayName = day === today ? words('today') : day === tomorrow ? words('tomorrow') : formatShortDate(day, locale);
  const closeSheet = () => setSheet((now) => (now?.day === day ? null : now));
  // The More button that opened the dialog, and where the focus goes once its tile has gone.
  const opener = useRef<HTMLButtonElement | null>(null);
  const lists = useRef<HTMLDivElement>(null);
  const optionsBox = useRef<HTMLElement>(null);
  const focusLists = () => (optionsBox.current ?? lists.current)?.focus({ preventScroll: true });
  useEffect(() => {
    if (!opener.current || opener.current.isConnected) return;
    opener.current = null;
    if (document.activeElement === document.body) focusLists();
  });
  const giveFocusBack = (event: Event) => {
    event.preventDefault();
    // Not today and Never go on to the note, which has the focus now.
    if (document.querySelector('[role="dialog"]')) return;
    if (opener.current?.isConnected) opener.current.focus();
    else focusLists();
  };

  const say = (text: string) => setNotice((now) => (shownDay.current === day ? { day, text } : now));
  // What went wrong is also said on another day, by the name of its own.
  const sayFailed = (text: string) => setNotice(shownDay.current === day ? { day, text } : { day: shownDay.current, text: plans('onDay', { day: dayName, text }) });

  const send = async (request: () => Promise<void>) => {
    if (sending.current.has(day)) return;
    sending.current.add(day);
    setBusyDays((days) => [...days, day]);
    say('');
    try {
      await request();
    } finally {
      sending.current.delete(day);
      setBusyDays((days) => days.filter((other) => other !== day));
    }
  };

  const log = (look: DayLook, itemIds = look.itemIds) => send(async () => {
    const { outfit, suggestionId } = look;
    try {
      const saved = await wear.mutateAsync({ outfitId: outfit.id, date: day, itemIds, ...(suggestionId ? { suggestionId } : {}) });
      closeSheet();
      say(words('logged'));
      const elsewhere = shownDay.current === day && itemIds && 'outfit_id' in saved && saved.outfit_id !== outfit.id
        ? `/dashboard/outfits/${saved.outfit_id}` : undefined;
      wearLogged(saved, day, elsewhere);
      if (elsewhere) router.push(elsewhere);
    } catch (error) {
      closeSheet();
      const name = await loggedOutfitName(error).catch(() => null);
      sayFailed(name ? words('alreadyLogged', { name }) : words('failed'));
    }
  });

  const planIt = (look: DayLook, name: string) => send(async () => {
    try {
      await plan.mutateAsync({ outfitId: look.outfit.id, date: day, suggestionId: look.suggestionId });
      await suggestions.refetch({ cancelRefetch: false });
      say(plans('plannedNamed', { name }));
    } catch (error) {
      sayFailed(planProblem(error));
    }
  });

  const canAsk = dayOptions.canAsk && !logged && !wears.isLoading && !wears.isError;
  const ask = (kind: Asking) => send(async () => {
    if (await dayOptions.ask(kind, requestFor(wish))) askedFor.current.add(day);
  });

  const confirmDismissal = async (note: string) => {
    if (!dismissing || dismiss.isPending) return;
    const { suggestionId, action } = dismissing;
    const stillAsked = (change: typeof dismissing | null) => setDismissing((now) => (now?.suggestionId === suggestionId ? change : now));
    stillAsked({ suggestionId, action });
    try {
      await dismiss.mutateAsync({ suggestionId, action, comment: note || undefined });
    } catch {
      stillAsked({ suggestionId, action, error: words('failed') });
      return;
    }
    stillAsked(null);
    if (askedFor.current.has(day) && shownDay.current === day && looks.every((look) => look.suggestionId === suggestionId)) void ask('more');
  };

  const tile = (look: DayLook) => {
    const name = titleOf(look.outfit);
    const ahead = day > today;
    const isPlanned = planned?.outfit.id === look.outfit.id || !!look.planned;
    // Until the day has been read, nobody can see what a plan would take the place of.
    const off = busy || (ahead && (isPlanned || !suggestions.data));
    const note = look.wornOn ? formatShortDate(look.wornOn, locale) : isPlanned && !ahead ? plans('planned') : null;
    return (
      <OutfitTile key={look.key} outfit={{ ...look.outfit, pieces: look.outfit.items, rating: look.rating }} across={across}>
        {note && <p className="pb-2 text-label font-normal tracking-normal text-muted-foreground">{note}</p>}
        <div className="flex gap-1">
          {/* While something is sent it is not `disabled`, which would drop the focus out of the list. */}
          <Button
            variant={ahead && isPlanned ? 'secondary' : 'outline'}
            className="h-auto min-h-11 min-w-0 flex-1 whitespace-normal px-1 py-1 aria-disabled:cursor-default aria-disabled:opacity-60"
            disabled={!ready || logged || !look.outfit.items.length}
            aria-disabled={off || undefined}
            aria-label={ahead ? plans(isPlanned ? 'plannedNamed' : 'planNamed', { name }) : undefined}
            onClick={() => { if (!off) void (ahead ? planIt(look, name) : log(look)); }}
          >
            {ahead ? plans(isPlanned ? 'planned' : 'plan') : words('wore')}
          </Button>
          <Button variant="outline" size="icon" className="h-11 w-11 shrink-0" aria-label={t('more', { name })} onClick={(event) => {
            opener.current = event.currentTarget;
            setSheet({ day, look });
          }}>
            <MoreHorizontal aria-hidden="true" className="h-5 w-5" />
          </Button>
        </div>
      </OutfitTile>
    );
  };

  const listWords = day > today ? null : (
    <WordRow
      label={plans('yours')}
      words={[{ key: 'yours', name: plans('yours') }, { key: 'past', name: words('past') }]}
      current={list}
      onChoose={setList}
    />
  );
  const line = notice.day === day ? notice.text : '';
  const askButton = (kind: Asking, main: boolean) => (
    <Button variant={main ? 'default' : 'outline'} disabled={!canAsk || busy} onClick={() => void ask(kind)}>
      {asking === kind ? t('generating') : kind === 'new' ? t('options.generateNew') : words('generate')}
    </Button>
  );

  return (
    <div className="-mt-3 lg:mt-0 lg:flex lg:items-start lg:gap-6">
      <div className="space-y-3 lg:sticky lg:top-20 lg:max-h-[calc(100dvh-6rem)] lg:w-[22rem] lg:shrink-0 lg:overflow-y-auto lg:border-r lg:pr-6">
        <div>
          <DayHeading
            title={dayName}
            first={!ready}
            last={!ready || day >= tomorrow}
            onStep={(days) => goTo(shiftDay(day, days))}
          >
            {day !== today && (
              <button type="button" className={DAY_BUTTON} aria-label={words('showToday')} onClick={() => goTo(today)}>
                <CalendarCheck aria-hidden="true" className="h-5 w-5" />
              </button>
            )}
          </DayHeading>
        </div>
        {wears.isLoading && <p>{common('loading')}</p>}
        {wears.isError && <ReadAgain message={to('calendar.wornError')} onRetry={() => void wears.refetch()} />}
        {logged ? (
          <>
            <Worn key={day} day={day} wears={worn} disabled={!ready || busy} onNotice={say} onLogged={(reply) => wearLogged(reply, day)} />
            <FreshOrWash wear={loggedWear} />
          </>
        ) : day >= today && (
          <Ask wish={wish} onWish={(change) => setChanged((before) => ({ ...before, ...change }))} current={day === today}>
            {!full && askButton('more', true)}
            {dayOptions.hasOptions && askButton('new', full)}
          </Ask>
        )}
        {dayOptions.countFailed && !logged && <ReadAgain message={to('calendar.suggestedError')} onRetry={dayOptions.countAgain} />}
        {dayOptions.problem && !logged && <p role="alert">{dayOptions.problem}</p>}
        <DayNotice>{line}</DayNotice>
      </div>

      <div ref={lists} tabIndex={-1} className={cn('mt-6 min-w-0 flex-1 space-y-6 outline-none lg:mt-0 lg:pb-0', line && 'pb-12')}>
        {day >= today && (!logged || looks.length > 0) && (
          <section ref={optionsBox} tabIndex={-1} aria-label={words('options')} className="space-y-2 outline-none">
            <h2 className={PLAN_HEADING}>{words('options')}</h2>
            {suggestions.isError ? (
              <ReadAgain message={to('calendar.suggestedError')} onRetry={() => void suggestions.refetch()} />
            ) : suggestions.isLoading || asking === 'new' ? (
              <GridLoading across={across} />
            ) : looks.length > 0 ? (
              <ul className={cn(listColumns(across), LIST_BLEED)}>
                {looks.map(({ suggestionId, isPlan, outfit }) => tile({ key: suggestionId, suggestionId, outfit, rating: outfit.rating, planned: isPlan }))}
              </ul>
            ) : suggestions.data && (
              <p className="text-muted-foreground">{plans('noSuggestions')}</p>
            )}
          </section>
        )}
        {!logged && !wears.isLoading && (listWords && list === 'past' ? (
          <PastOutfits
            day={day}
            across={across}
            heading={listWords}
            tile={({ wear_id: wearId, local_date: wornOn, outfit }) =>
              tile({ key: wearId, outfit, rating: outfit.feedback?.rating ?? null, itemIds: outfit.items.map((item) => item.id), wornOn })}
          />
        ) : (
          <YourOutfits
            short
            day={day > today ? day : undefined}
            waiting={day > today && (busy || !suggestions.data)}
            across={across}
            heading={listWords}
            tile={(outfit) => tile({ key: outfit.id, outfit: { ...outfit, items: outfit.pieces } as unknown as Outfit, rating: outfit.rating })}
          />
        ))}
      </div>

      {sheet && (
        <LookSheet
          key={sheet.key}
          look={sheet}
          basePieceId={wish.piece?.id}
          disabled={!ready || busy}
          onSwap={day > today || logged ? undefined : (itemIds) => void log(sheet, itemIds)}
          onDismiss={(action) => {
            setSheet(null);
            setDismissing({ suggestionId: sheet.suggestionId!, action });
          }}
          onClose={() => setSheet(null)}
          onCloseAutoFocus={giveFocusBack}
        />
      )}
      <RejectNoteDialog
        open={!!dismissing}
        pending={dismiss.isPending}
        error={dismissing?.error}
        confirmLabel={words(dismissing?.action === 'never' ? 'never' : 'notToday')}
        onCancel={() => setDismissing(null)}
        onConfirm={(note) => void confirmDismissal(note)}
        onCloseAutoFocus={giveFocusBack}
      />
    </div>
  );
}
