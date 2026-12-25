'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { DayPicture } from '@/components/look/month/day-picture';
import { PLAN_HEADING } from '@/components/look/plan/styles';
import { OutfitCardRating } from '@/components/outfits/outfit-card-rating';
import { UndoWearActions } from '@/components/undo-wear-actions';
import { cardOutfit } from '@/lib/hooks/use-day-outfits';
import type { WearReply } from '@/lib/hooks/use-logged-wear';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import { useInfiniteOutfits, type Outfit } from '@/lib/hooks/use-outfits';
import { isWornSuggestion, useSuggestionCards, type WearEntry } from '@/lib/hooks/use-wears';
import { isPairingSuggestion } from '@/lib/outfits/calendar-indicators';
import { PICTURE_ASPECT } from '@/components/look/outfit/picture-frame';
import { cn } from '@/lib/utils';

const usable = (outfit: Outfit) => outfit.status !== 'rejected' && outfit.status !== 'expired';

export function Worn({ day, wears, disabled, onNotice, onLogged }: {
  day: string;
  wears: WearEntry[];
  disabled: boolean;
  onNotice: (message: string) => void;
  onLogged: (reply: WearReply) => void;
}) {
  const t = useTranslations('outfits.day');
  const titleOf = useOutfitTitle();
  // The suggestions are fetched only once Replace is opened.
  const [replacing, setReplacing] = useState(false);
  const suggested = useSuggestionCards(day, replacing);
  const saved = useInfiniteOutfits({ is_lookbook: true, owned_only: true });
  const moreSaved = replacing && saved.hasNextPage && !saved.isFetching && !saved.isError;
  const { fetchNextPage } = saved;
  useEffect(() => { if (moreSaved) void fetchNextPage(); }, [moreSaved, fetchNextPage]);

  const offered = (replacing ? suggested.data ?? [] : []).filter((row) =>
    row.status !== 'not_today' && row.status !== 'swapped' && !isPairingSuggestion(row) && !isWornSuggestion(row, wears));
  const taken = new Set([...wears.map(({ outfit }) => outfit.id), ...offered.map((row) => row.outfit_id)]);
  const choices = [
    ...offered.map((row) => ({ ...cardOutfit(row), choiceKey: row.id, suggestionId: row.id })).filter(usable),
    ...(saved.data?.pages.flatMap((page) => page.outfits) ?? []).filter((outfit) => usable(outfit) && !taken.has(outfit.id)),
  ];
  const only = wears.length === 1;

  return (
    <section aria-label={t('worn')}>
      <h2 className={PLAN_HEADING}>{t('worn')}</h2>
      <ul className="space-y-4">
        {wears.map(({ wear_id: wearId, outfit }) => (
          <li key={wearId} className={cn('mt-2 flex items-center gap-4', only && 'lg:block')}>
            <Link href={`/dashboard/outfits/${outfit.id}`} tabIndex={-1} aria-hidden className={cn('w-28 shrink-0', only && 'lg:block lg:w-full')}>
              <DayPicture outfit={outfit} fit="contain" className={cn(PICTURE_ASPECT, 'w-full', only && 'lg:aspect-auto lg:h-[min(27rem,calc(100dvh-24rem))]')} />
            </Link>
            <div className="min-w-0 flex-1 space-y-2 [&_button]:min-h-11">
              <Link href={`/dashboard/outfits/${outfit.id}`} className="block min-h-11 py-2 text-xl font-semibold leading-6">
                <span className="line-clamp-3 break-words">{titleOf(outfit)}</span>
              </Link>
              <div className="flex flex-wrap gap-1">
                {/* Replacing needs a free day, so it is offered only when this undo leaves none. */}
                <UndoWearActions
                  outfit={outfit}
                  wearId={wearId}
                  date={day}
                  choices={choices}
                  choicesPending={suggested.isLoading || saved.isLoading}
                  choicesFailed={suggested.isError || saved.isError}
                  onReplaceOpen={setReplacing}
                  canReplace={only}
                  disabled={disabled}
                  onNotice={onNotice}
                  onLogged={onLogged}
                />
                <OutfitCardRating outfitId={outfit.id} rating={outfit.feedback?.rating ?? null} />
              </div>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
