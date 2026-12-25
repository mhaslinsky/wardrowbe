'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';
import { useLocale, useTranslations } from 'next-intl';
import { LIST_BLEED, listColumns } from '@/components/look/list-grid';
import { DayPicture } from '@/components/look/month/day-picture';
import { PICTURE_ASPECT } from '@/components/look/outfit/picture-frame';
import { OutfitTile, type ListedOutfit } from '@/components/look/outfits/outfit-tile';
import { rememberedAcross } from '@/components/look/outfits/use-outfits-view';
import { ReadAgain } from '@/components/look/read-again';
import { useLookedAtAgain } from '@/components/look/use-looked-at-again';
import { shiftDay } from '@/components/look/week-strip';
import { Button } from '@/components/ui/button';
import { usePlanOutfit, useRemovePlans } from '@/lib/hooks/use-day-outfits';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { usePreferences } from '@/lib/hooks/use-preferences';
import { useUserProfile, useUserToday } from '@/lib/hooks/use-user';
import { cn, formatShortDate } from '@/lib/utils';
import { DayHeading, DayNotice } from './day-heading';
import { OPTION_DAYS, PLAN_DAYS, planDay, planPath } from './plan-day';
import { PLAN_HEADING, PLAN_LINK } from './styles';
import { useDayOptions } from './use-day-options';
import { usePlanProblem } from './use-plan-problem';
import { YourOutfits } from './your-outfits';

const listed = (outfit: Outfit & { rating: number | null }): ListedOutfit => ({ ...outfit, pieces: outfit.items });

export function PlanScreen() {
  useLookedAtAgain();
  const t = useTranslations('outfits.plan');
  const to = useTranslations('outfits');
  const words = useTranslations('outfits.day');
  const ask = useTranslations('suggest');
  const common = useTranslations('common');
  const locale = useLocale();
  const titleOf = useOutfitTitle();
  const planProblem = usePlanProblem();
  const router = useRouter();
  const asked = useSearchParams().get('date');
  const profile = useUserProfile();
  const today = useUserToday()();
  // Without a profile the day is read in UTC, as everywhere else.
  const known = !!profile.data || profile.isError;
  const tomorrow = shiftDay(today, 1);
  const day = planDay(asked, today) ?? tomorrow;
  const { data: preferences } = usePreferences();
  const dayOptions = useDayOptions(day, known);
  const { suggestions, planned, full, asking } = dayOptions;
  const plan = usePlanOutfit();
  const remove = useRemovePlans();
  const [across] = useState(rememberedAcross);
  const [notice, setNotice] = useState({ day: '', text: '' });
  const [busy, setBusy] = useState(false);
  // A second tap lands before the buttons have been drawn again.
  const sending = useRef(false);
  const planBox = useRef<HTMLElement>(null);
  const planName = useRef<HTMLHeadingElement>(null);
  // The button that had the focus when it was pressed, and the plan that may take it off the screen.
  const pressed = useRef<{ day: string; outfitId?: string; button: Element | null } | null>(null);
  const shownDay = useRef(day);

  useEffect(() => {
    if (known && asked !== day) router.replace(planPath(day));
  }, [known, asked, day, router]);

  // An earlier plan left open by Build is no suggestion.
  const options = dayOptions.open.filter((look) => !look.isPlan);

  useEffect(() => { shownDay.current = day; }, [day]);

  useEffect(() => {
    const due = pressed.current;
    if (!due || busy || (due.day === day && due.outfitId !== planned?.outfit.id)) return;
    pressed.current = null;
    if (due.day !== day || !due.button || due.button.isConnected || document.activeElement !== document.body) return;
    (planName.current ?? planBox.current)?.focus();
  });

  const dayName = (date: string) => (date === tomorrow ? words('tomorrow') : formatShortDate(date, locale));

  const send = async (request: () => Promise<unknown>, done: string, problem: (error: unknown) => string) => {
    if (sending.current) return;
    sending.current = true;
    pressed.current = { day, button: document.activeElement === document.body ? null : document.activeElement };
    setBusy(true);
    setNotice({ day, text: '' });
    try {
      await request();
      // The answer has marked the day stale; this joins that read, so the plan on top is the new one.
      const { data } = await suggestions.refetch({ cancelRefetch: false });
      // What the day now holds, which may be another outfit than the one asked for, or still the old one.
      pressed.current.outfitId = data?.find((look) => look.isPlan)?.outfit.id;
      // Said only on its own day, where the plan can be seen.
      setNotice((now) => (shownDay.current === day ? { day, text: done } : now));
    } catch (error) {
      pressed.current = null;
      const text = problem(error);
      setNotice(shownDay.current === day ? { day, text } : { day: shownDay.current, text: t('onDay', { day: dayName(day), text }) });
    } finally {
      sending.current = false;
      setBusy(false);
    }
  };

  const planIt = (outfitId: string, name: string, suggestionId?: string) => send(
    () => plan.mutateAsync({ outfitId, date: day, suggestionId }),
    t('plannedNamed', { name }),
    planProblem,
  );

  const removePlan = () => send(() => remove.mutateAsync(day), t('removed'), () => t('removeFailed'));

  // Until the day has been read, nobody can see what a plan would take the place of.
  const waiting = busy || !suggestions.data;
  // Two suggestions can be one outfit with other small pieces, so those go by their own id.
  const tile = (outfit: ListedOutfit, suggestionId?: string) => {
    const name = titleOf(outfit as unknown as Outfit);
    const current = outfit.id === planned?.outfit.id;
    const off = current || waiting;
    return (
      <OutfitTile key={suggestionId ?? outfit.id} outfit={outfit} across={across}>
        {/* Not `disabled`, which would drop the focus out of the list. */}
        <Button
          variant={current ? 'secondary' : 'outline'}
          className="h-11 w-full px-1 aria-disabled:cursor-default aria-disabled:opacity-60"
          aria-disabled={off || undefined}
          aria-label={t(current ? 'plannedNamed' : 'planNamed', { name })}
          onClick={() => { if (!off) void planIt(outfit.id, name, suggestionId); }}
        >
          {t(current ? 'planned' : 'plan')}
        </Button>
      </OutfitTile>
    );
  };

  if (!known) return <p role="status">{common('loading')}</p>;

  const canGenerate = day <= shiftDay(today, OPTION_DAYS);
  const line = notice.day === day ? notice.text : '';

  return (
    <div className="-mt-3 lg:mt-0 lg:flex lg:items-start lg:gap-6">
      <div className="space-y-3 lg:sticky lg:top-20 lg:w-[22rem] lg:shrink-0 lg:border-r lg:pr-6">
        <div>
          <DayHeading
            title={dayName(day)}
            first={day <= tomorrow}
            last={day >= shiftDay(today, PLAN_DAYS)}
            onStep={(days) => router.push(planPath(shiftDay(day, days)))}
          />
        </div>

        <section ref={planBox} tabIndex={-1} aria-label={t('planned')} className="outline-none">
          <h2 className={PLAN_HEADING}>{t('planned')}</h2>
          {suggestions.isLoading ? (
            <p className="py-3">{common('loading')}</p>
          ) : planned ? (
            <div className="mt-2 flex items-center gap-4 lg:block">
              <Link href={`/dashboard/outfits/${planned.outfit.id}`} tabIndex={-1} aria-hidden className="w-28 shrink-0 lg:block lg:w-full">
                <DayPicture outfit={planned.outfit} fit="contain" className={`${PICTURE_ASPECT} w-full lg:aspect-auto lg:h-[min(27rem,calc(100dvh-24rem))]`} />
              </Link>
              <div className="min-w-0 flex-1 lg:flex lg:items-start lg:justify-between lg:gap-4 lg:pt-3">
                <h3 ref={planName} tabIndex={-1} className="min-w-0 font-sans">
                  <Link href={`/dashboard/outfits/${planned.outfit.id}`} className="block min-h-11 min-w-0 py-2 text-xl font-semibold leading-6">
                    <span className="line-clamp-3 break-words">{titleOf(planned.outfit)}</span>
                  </Link>
                </h3>
                <Button variant="outline" className="h-11 aria-disabled:opacity-60" aria-disabled={busy || undefined} onClick={() => void removePlan()}>
                  {common('remove')}
                </Button>
              </div>
            </div>
          ) : !suggestions.isError && (
            <p className="py-3 text-xl font-semibold">{t('nothing')}</p>
          )}
          {suggestions.isError && <ReadAgain message={to('calendar.suggestedError')} onRetry={() => void suggestions.refetch()} />}
        </section>

        <DayNotice>{line}</DayNotice>
      </div>

      <div className={cn('mt-6 min-w-0 flex-1 space-y-6 lg:mt-0 lg:pb-0', line && 'pb-12')}>
        {(options.length > 0 || canGenerate) && (
          <section aria-label={words('options')}>
            <div className="mb-1 flex items-center justify-between gap-3">
              <h2 className={PLAN_HEADING}>{words('options')}</h2>
              {canGenerate && (
                <button type="button" className={PLAN_LINK} disabled={!dayOptions.canAsk || busy} onClick={() => void dayOptions.ask(full ? 'new' : 'more', { occasion: preferences?.default_occasion || 'casual' })}>
                  {asking ? common('loading') : full ? ask('options.generateNew') : words('generate')}
                </button>
              )}
            </div>
            {canGenerate && dayOptions.countFailed && <ReadAgain message={to('calendar.suggestedError')} onRetry={dayOptions.countAgain} />}
            {dayOptions.problem && <p role="alert">{dayOptions.problem}</p>}
            {options.length > 0 ? (
              <ul className={cn(listColumns(across), LIST_BLEED)}>{options.map((look) => tile(listed(look.outfit), look.suggestionId))}</ul>
            ) : suggestions.data && (
              <p className="text-muted-foreground">{t('noSuggestions')}</p>
            )}
          </section>
        )}
        <YourOutfits day={day} waiting={waiting} across={across} tile={tile} />
      </div>
    </div>
  );
}
