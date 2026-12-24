'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';
import { useLocale, useTranslations } from 'next-intl';
import { LIST_BLEED, listColumns } from '@/components/look/list-grid';
import { DayPicture } from '@/components/look/month/day-picture';
import { OutfitTile, type ListedOutfit } from '@/components/look/outfits/outfit-tile';
import { rememberedAcross } from '@/components/look/outfits/use-outfits-view';
import { useLookedAtAgain } from '@/components/look/use-looked-at-again';
import { shiftDay } from '@/components/look/week-strip';
import { Button } from '@/components/ui/button';
import { useDaySuggestions, useGenerateDayOptions, usePlanOutfit, useRemovePlans } from '@/lib/hooks/use-day-outfits';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { usePreferences } from '@/lib/hooks/use-preferences';
import { useUserProfile, useUserToday } from '@/lib/hooks/use-user';
import { cn, formatShortDate } from '@/lib/utils';
import { DayHeading, DayNotice } from './day-heading';
import { OPTION_DAYS, PLAN_DAYS, planDay, planPath } from './plan-day';
import { PLAN_HEADING, PLAN_LINK } from './styles';
import { usePlanProblem } from './use-plan-problem';
import { YourOutfits } from './your-outfits';

const listed = (outfit: Outfit & { rating: number | null }): ListedOutfit => ({ ...outfit, pieces: outfit.items });

export function PlanScreen() {
  useLookedAtAgain();
  const t = useTranslations('outfits.plan');
  const to = useTranslations('outfits');
  const words = useTranslations('outfits.day');
  const common = useTranslations('common');
  const locale = useLocale();
  const titleOf = useOutfitTitle();
  const router = useRouter();
  const asked = useSearchParams().get('date');
  const profile = useUserProfile();
  const today = useUserToday()();
  // Without a profile the day is read in UTC, as everywhere else.
  const known = !!profile.data || profile.isError;
  const tomorrow = shiftDay(today, 1);
  const day = planDay(asked, today) ?? tomorrow;
  const { data: preferences } = usePreferences();
  const suggestions = useDaySuggestions(day, known);
  const plan = usePlanOutfit();
  const planProblem = usePlanProblem();
  const remove = useRemovePlans();
  const generate = useGenerateDayOptions();
  const [across] = useState(rememberedAcross);
  const [notice, setNotice] = useState({ day: '', text: '' });
  const [busy, setBusy] = useState(false);
  // A second tap lands before the buttons have been drawn again.
  const sending = useRef(false);
  const asking = useRef(false);
  const planBox = useRef<HTMLElement>(null);

  useEffect(() => {
    if (known && asked !== day) router.replace(planPath(day));
  }, [known, asked, day, router]);

  const looks = suggestions.data ?? [];
  const planned = looks.find((look) => look.origin === 'manual');
  // An earlier plan left open by Build is no suggestion.
  const options = looks.filter((look) => look.origin !== 'manual');

  const send = async (request: () => Promise<unknown>, done: string, problem: (error: unknown) => string) => {
    if (sending.current) return false;
    sending.current = true;
    setBusy(true);
    setNotice({ day, text: '' });
    try {
      await request();
      // The answer has marked the day stale; this joins that read, so the plan on top is the new one.
      await suggestions.refetch({ cancelRefetch: false });
      setNotice({ day, text: done });
      return true;
    } catch (error) {
      setNotice({ day, text: problem(error) });
      return false;
    } finally {
      sending.current = false;
      setBusy(false);
    }
  };

  const planIt = (outfitId: string, name: string) => send(
    () => plan.mutateAsync({ outfitId, date: day }),
    t('plannedNamed', { name }),
    planProblem,
  );

  const removePlan = async () => {
    // Its button is gone, and the focus with it.
    if (await send(() => remove.mutateAsync(day), t('removed'), () => t('removeFailed'))) planBox.current?.focus();
  };

  // Each request is a paid AI call.
  const getOptions = () => {
    if (asking.current) return;
    asking.current = true;
    generate.mutate(
      { date: day, occasion: preferences?.default_occasion || 'casual' },
      { onSettled: () => { asking.current = false; } },
    );
  };

  // Two suggestions can be one outfit with other small pieces, so those go by their own id.
  const tile = (outfit: ListedOutfit, key = outfit.id) => {
    const name = titleOf(outfit as unknown as Outfit);
    const current = outfit.id === planned?.outfit.id;
    const off = busy || current;
    return (
      <OutfitTile key={key} outfit={outfit} across={across}>
        {/* Not `disabled`, which would drop the focus out of the list. */}
        <Button
          variant={current ? 'secondary' : 'outline'}
          className="h-11 w-full px-1 aria-disabled:cursor-default aria-disabled:opacity-60"
          aria-disabled={off || undefined}
          aria-label={t(current ? 'plannedNamed' : 'planNamed', { name })}
          onClick={() => { if (!off) void planIt(outfit.id, name); }}
        >
          {t(current ? 'planned' : 'plan')}
        </Button>
      </OutfitTile>
    );
  };

  if (!known) return <p role="status">{common('loading')}</p>;

  const generating = generate.isPending;
  const canGenerate = day <= shiftDay(today, OPTION_DAYS);
  const line = notice.day === day ? notice.text : '';

  return (
    <div className="-mt-3 lg:mt-0 lg:flex lg:items-start lg:gap-6">
      <div className="space-y-3 lg:sticky lg:top-20 lg:w-[22rem] lg:shrink-0 lg:border-r lg:pr-6">
        <div>
          <DayHeading
            title={day === tomorrow ? words('tomorrow') : formatShortDate(day, locale)}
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
                <DayPicture outfit={planned.outfit} fit="contain" className="aspect-[3/4] w-full lg:aspect-auto lg:h-[min(27rem,calc(100dvh-24rem))]" />
              </Link>
              <div className="min-w-0 flex-1 lg:flex lg:items-start lg:justify-between lg:gap-4 lg:pt-3">
                <Link href={`/dashboard/outfits/${planned.outfit.id}`} className="block min-h-11 min-w-0 py-2 text-xl font-semibold leading-6">
                  <span className="line-clamp-3 break-words">{titleOf(planned.outfit)}</span>
                </Link>
                <Button variant="outline" className="h-11 aria-disabled:opacity-60" aria-disabled={busy || undefined} onClick={() => void removePlan()}>
                  {common('remove')}
                </Button>
              </div>
            </div>
          ) : !suggestions.isError && (
            <p className="py-3 text-xl font-semibold">{t('nothing')}</p>
          )}
          {suggestions.isError && (
            <div role="alert" className="flex flex-wrap items-center gap-3 py-2">
              <p>{to('calendar.suggestedError')}</p>
              <Button variant="outline" className="h-11" onClick={() => void suggestions.refetch()}>{common('tryAgain')}</Button>
            </div>
          )}
        </section>

        <DayNotice>{line}</DayNotice>
      </div>

      <div className={cn('mt-6 min-w-0 flex-1 space-y-6 lg:mt-0 lg:pb-0', line && 'pb-12')}>
        {(options.length > 0 || canGenerate) && (
          <section aria-label={words('options')}>
            <div className="mb-1 flex items-center justify-between gap-3">
              <h2 className={PLAN_HEADING}>{words('options')}</h2>
              {canGenerate && (
                <button type="button" className={PLAN_LINK} disabled={generating} onClick={getOptions}>
                  {generating ? common('loading') : words('generate')}
                </button>
              )}
            </div>
            {generate.isError && generate.variables?.date === day && <p role="alert">{words('generateFailed')}</p>}
            {options.length > 0 ? (
              <ul className={cn(listColumns(across), LIST_BLEED)}>{options.map((look) => tile(listed(look.outfit), look.suggestionId))}</ul>
            ) : suggestions.data && (
              <p className="text-muted-foreground">{t('noSuggestions')}</p>
            )}
          </section>
        )}
        <YourOutfits day={day} across={across} tile={tile} />
      </div>
    </div>
  );
}
