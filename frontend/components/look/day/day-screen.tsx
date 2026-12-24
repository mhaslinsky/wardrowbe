'use client';

import { useRouter } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';
import { CalendarCheck, MoreHorizontal } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { GridLoading, LIST_BLEED, listColumns } from '@/components/look/list-grid';
import { OutfitTile } from '@/components/look/outfits/outfit-tile';
import { rememberedAcross } from '@/components/look/outfits/use-outfits-view';
import { DAY_BUTTON, DayHeading, DayNotice } from '@/components/look/plan/day-heading';
import { isDay } from '@/components/look/plan/plan-day';
import { PLAN_HEADING } from '@/components/look/plan/styles';
import { usePlanProblem } from '@/components/look/plan/use-plan-problem';
import { YourOutfits } from '@/components/look/plan/your-outfits';
import { useAddressQuery } from '@/components/look/use-address-query';
import { useLookedAtAgain } from '@/components/look/use-looked-at-again';
import { shiftDay } from '@/components/look/week-strip';
import { WordRow } from '@/components/look/word-row';
import { RejectNoteDialog } from '@/components/reject-note-dialog';
import { Button } from '@/components/ui/button';
import { api, ApiError } from '@/lib/api';
import { loggedOutfitName, useDaySuggestions, useDismissDaySuggestion, useGenerateDayOptions, useLogDayWear, usePlanOutfit } from '@/lib/hooks/use-day-outfits';
import { useItem } from '@/lib/hooks/use-items';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { usePreferences } from '@/lib/hooks/use-preferences';
import { useUserProfile, useUserToday } from '@/lib/hooks/use-user';
import { useSuggestionsBetween, useWearsBetween } from '@/lib/hooks/use-wears';
import { cn, formatShortDate } from '@/lib/utils';
import { Ask, requestFor, type Wish } from './ask';
import { LookSheet, type DayLook, type Dismissal } from './look-sheet';
import { PastOutfits } from './past-outfits';
import { Worn } from './worn';

const asWritten = (query: string) => query;

// What the server counts towards the day's options, and so what a new request has to pass over first.
const isOption = ({ origin }: { origin: string }) => ['scheduled', 'on_demand', 'external'].includes(origin);
const isPoorlyRated = (rating: number | null) => rating !== null && rating < 3;

async function passOver(suggestionIds: string[]) {
  await Promise.all(suggestionIds.map(async (id) => {
    try {
      await api.post(`/suggestions/${id}/skip`);
    } catch (error) {
      // Worn or dismissed in the meantime, so there is nothing left to pass over.
      if (!(error instanceof ApiError) || error.status !== 409) throw error;
    }
  }));
}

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
  const suggestions = useDaySuggestions(day, ready && day >= today);
  const open = day >= today ? suggestions.data ?? [] : [];
  const planned = open.find((look) => look.origin === 'manual');
  // An earlier plan left open by Build is no suggestion for a day ahead.
  const looks = open.filter((look) => day === today || look.origin !== 'manual' || look === planned);
  // The day's list leaves out an option that is also the plan, but the server still counts it.
  const everyRow = useSuggestionsBetween(day, day, !!planned);
  const behindPlan = planned ? (everyRow.data ?? []).filter((row) =>
    isOption(row) && (row.status === 'suggested' || row.status === 'viewed')
    && open.some((look) => look.origin === 'manual' && look.outfit.id === row.outfit_id)) : [];
  const options = looks.filter(isOption);
  const counted = options.filter((look) => !isPoorlyRated(look.outfit.rating)).length + behindPlan.length;
  const enough = counted >= (preferences?.options_per_day ?? 3);

  const wear = useLogDayWear();
  const plan = usePlanOutfit();
  const planProblem = usePlanProblem();
  const dismiss = useDismissDaySuggestion();
  const generate = useGenerateDayOptions({ toastsOwnErrors: true });
  const [across] = useState(rememberedAcross);
  const [notice, setNotice] = useState({ day, text: '' });
  const [problem, setProblem] = useState({ day, text: '' });
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState<'more' | 'new' | null>(null);
  const [sheet, setSheet] = useState<DayLook | null>(null);
  const [dismissing, setDismissing] = useState<{ suggestionId: string; action: Dismissal; error?: string } | null>(null);
  const [list, setList] = useState('yours');
  // A second tap lands before the buttons have been drawn again.
  const sending = useRef(false);
  // The day whose options were asked for here: once all of them are turned down, more are fetched.
  const askedFor = useRef('');
  const shownDay = useRef(day);
  useEffect(() => {
    shownDay.current = day;
    return () => { shownDay.current = ''; };
  }, [day]);

  const say = (text: string) => setNotice({ day, text });

  const send = async (request: () => Promise<void>) => {
    if (sending.current) return;
    sending.current = true;
    setBusy(true);
    say('');
    try {
      await request();
    } finally {
      sending.current = false;
      setBusy(false);
    }
  };

  const log = (look: DayLook, itemIds = look.itemIds) => send(async () => {
    const { outfit, suggestionId } = look;
    try {
      const saved = await wear.mutateAsync({ outfitId: outfit.id, date: day, itemIds, ...(suggestionId ? { suggestionId } : {}) });
      setSheet(null);
      say(words('logged'));
      if (shownDay.current === day && itemIds && 'outfit_id' in saved && saved.outfit_id !== outfit.id) router.push(`/dashboard/outfits/${saved.outfit_id}`);
    } catch (error) {
      setSheet(null);
      const name = await loggedOutfitName(error).catch(() => null);
      say(name ? words('alreadyLogged', { name }) : words('failed'));
    }
  });

  const planIt = (look: DayLook, name: string) => send(async () => {
    try {
      await plan.mutateAsync({ outfitId: look.outfit.id, date: day });
      await suggestions.refetch({ cancelRefetch: false });
      say(plans('plannedNamed', { name }));
    } catch (error) {
      say(planProblem(error));
    }
  });

  const canAsk = ready && !logged && !wears.isLoading && !wears.isError && !suggestions.isLoading && !suggestions.isError
    && !everyRow.isLoading && !everyRow.isError;
  // Each request is a paid AI call.
  const ask = (kind: 'more' | 'new') => send(async () => {
    const before = new Set(looks.map((look) => look.suggestionId));
    let failure = words('failed');
    setAsking(kind);
    setProblem({ day, text: '' });
    try {
      if (kind === 'new') await passOver([...options.map((look) => look.suggestionId), ...behindPlan.map((row) => row.id)]);
      failure = words('generateFailed');
      try {
        await generate.mutateAsync({ date: day, ...requestFor(wish) });
      } catch (error) {
        // The line on the page says it all for AI that is off; other reasons, such as no location, come from the server.
        if (error instanceof Error && !(error instanceof ApiError && [401, 503].includes(error.status))) toast.error(error.message);
        throw error;
      }
      askedFor.current = day;
      if (shownDay.current !== day) return;
      // The answer has marked the day stale; this joins that read.
      const read = await suggestions.refetch({ cancelRefetch: false });
      if (read.isError) throw read.error;
      const listed = read.data ?? [];
      setProblem({ day, text: !listed.length ? t('noOpenSuggestions') : listed.every((look) => before.has(look.suggestionId)) ? t('nothingNew') : '' });
    } catch (error) {
      setProblem({ day, text: error instanceof ApiError && error.status === 503 ? t('aiOff') : failure });
      // Some may have been passed over already.
      if (shownDay.current === day) {
        void suggestions.refetch();
        if (planned) void everyRow.refetch();
      }
    } finally {
      setAsking(null);
    }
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
    if (askedFor.current === day && shownDay.current === day && looks.every((look) => look.suggestionId === suggestionId)) void ask('more');
  };

  const tile = (look: DayLook) => {
    const name = titleOf(look.outfit);
    const ahead = day > today;
    const isPlanned = planned?.outfit.id === look.outfit.id || !!look.planned;
    const off = busy || (ahead && isPlanned);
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
          <Button variant="outline" size="icon" className="h-11 w-11 shrink-0" aria-label={t('more', { name })} onClick={() => setSheet(look)}>
            <MoreHorizontal aria-hidden="true" className="h-5 w-5" />
          </Button>
        </div>
      </OutfitTile>
    );
  };

  const lists = day > today ? null : (
    <WordRow
      label={plans('yours')}
      words={[{ key: 'yours', name: plans('yours') }, { key: 'past', name: words('past') }]}
      current={list}
      onChoose={setList}
    />
  );
  const line = notice.day === day ? notice.text : '';
  const trouble = problem.day === day ? problem.text : '';
  const askButton = (kind: 'more' | 'new', main: boolean) => (
    <Button variant={main ? 'default' : 'outline'} disabled={!canAsk || busy} onClick={() => void ask(kind)}>
      {asking === kind ? t('generating') : kind === 'new' ? t('options.generateNew') : words('generate')}
    </Button>
  );

  return (
    <div className="-mt-3 lg:mt-0 lg:flex lg:items-start lg:gap-6">
      <div className="space-y-3 lg:sticky lg:top-20 lg:max-h-[calc(100dvh-6rem)] lg:w-[22rem] lg:shrink-0 lg:overflow-y-auto lg:border-r lg:pr-6">
        <div>
          <DayHeading
            title={day === today ? words('today') : day === tomorrow ? words('tomorrow') : formatShortDate(day, locale)}
            first={!ready}
            last={!ready || day >= tomorrow}
            onStep={(days) => goTo(shiftDay(day, days))}
          >
            {day !== today && (
              <button type="button" className={DAY_BUTTON} aria-label={words('today')} onClick={() => goTo(today)}>
                <CalendarCheck aria-hidden="true" className="h-5 w-5" />
              </button>
            )}
          </DayHeading>
        </div>
        {wears.isLoading && <p>{common('loading')}</p>}
        {wears.isError && <ReadAgain message={to('calendar.wornError')} onRetry={() => void wears.refetch()} />}
        {logged ? (
          <Worn key={day} day={day} wears={worn} disabled={!ready || busy} onNotice={say} />
        ) : day >= today && (
          <Ask wish={wish} onWish={(change) => setChanged((before) => ({ ...before, ...change }))} current={day === today}>
            {!enough && askButton('more', true)}
            {options.length > 0 && askButton('new', enough)}
          </Ask>
        )}
        {everyRow.isError && !logged && <ReadAgain message={to('calendar.suggestedError')} onRetry={() => void everyRow.refetch()} />}
        {trouble && !logged && <p role="alert">{trouble}</p>}
        <DayNotice>{line}</DayNotice>
      </div>

      <div className={cn('mt-6 min-w-0 flex-1 space-y-6 lg:mt-0 lg:pb-0', line && 'pb-12')}>
        {day >= today && (!logged || looks.length > 0) && (
          <section aria-label={words('options')} className="space-y-2">
            <h2 className={PLAN_HEADING}>{words('options')}</h2>
            {suggestions.isError ? (
              <ReadAgain message={to('calendar.suggestedError')} onRetry={() => void suggestions.refetch()} />
            ) : suggestions.isLoading || asking === 'new' ? (
              <GridLoading across={across} />
            ) : looks.length > 0 ? (
              <ul className={cn(listColumns(across), LIST_BLEED)}>
                {looks.map(({ suggestionId, origin, outfit }) => tile({ key: suggestionId, suggestionId, outfit, rating: outfit.rating, planned: origin === 'manual' }))}
              </ul>
            ) : suggestions.data && (
              <p className="text-muted-foreground">{plans('noSuggestions')}</p>
            )}
          </section>
        )}
        {!logged && !wears.isLoading && (lists && list === 'past' ? (
          <PastOutfits
            day={day}
            across={across}
            heading={lists}
            tile={({ wear_id: wearId, local_date: wornOn, outfit }) =>
              tile({ key: wearId, outfit, rating: outfit.feedback?.rating ?? null, itemIds: outfit.items.map((item) => item.id), wornOn })}
          />
        ) : (
          <YourOutfits
            short
            day={day > today ? day : undefined}
            across={across}
            heading={lists}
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
        />
      )}
      <RejectNoteDialog
        open={!!dismissing}
        pending={dismiss.isPending}
        error={dismissing?.error}
        confirmLabel={words(dismissing?.action === 'never' ? 'never' : 'notToday')}
        onCancel={() => setDismissing(null)}
        onConfirm={(note) => void confirmDismissal(note)}
      />
    </div>
  );
}

function ReadAgain({ message, onRetry }: { message: string; onRetry: () => void }) {
  const common = useTranslations('common');
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 py-2">
      <p>{message}</p>
      <Button variant="outline" className="h-11" onClick={onRetry}>{common('tryAgain')}</Button>
    </div>
  );
}
