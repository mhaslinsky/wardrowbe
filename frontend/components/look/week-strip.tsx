'use client';

import Link from 'next/link';
import { Plus } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { DayPicture } from '@/components/look/month/day-picture';
import { picturePieces } from '@/components/look/month/month-data';
import { isOpenPlan, type SuggestionCard } from '@/lib/hooks/use-day-outfits';
import type { Outfit } from '@/lib/hooks/use-outfits';
import type { WearEntry } from '@/lib/hooks/use-wears';
import { cn } from '@/lib/utils';
import silhouettes from './silhouettes.json';

// A narrow phone drops the oldest days, so that every day stays 44 px wide.
const ROOM: Record<number, string> = { [-6]: 'max-[395px]:hidden', [-5]: 'max-[351px]:hidden' };

export function shiftDay(date: string, offset: number) {
  const parsed = new Date(`${date}T12:00:00Z`);
  parsed.setUTCDate(parsed.getUTCDate() + offset);
  return parsed.toISOString().slice(0, 10);
}

function Silhouette({ className }: { className: string }) {
  const [shape] = silhouettes.masculine;
  return (
    <svg viewBox={`0 0 ${shape.box[0]} ${shape.box[1]}`} aria-hidden="true" className={cn('h-full w-full fill-current', className)}>
      <path d={shape.path} />
    </svg>
  );
}

/** The outfit's picture, else its main pieces; null when there is nothing to draw. */
function pictureOf(outfit: Outfit) {
  if (outfit.card_image_url) {
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={outfit.card_image_url} alt="" className="h-[60px] w-10 object-contain" />;
  }
  return picturePieces(outfit).length ? <DayPicture outfit={outfit} piecesOnly most={4} className="h-[60px] w-10 p-0.5" /> : null;
}

export function WeekStrip({ today, wears, ahead }: {
  today: string;
  wears: WearEntry[];
  /** Every suggestion of the days ahead, oldest first. */
  ahead: SuggestionCard[];
}) {
  const t = useTranslations('dashboard.today');
  const locale = useLocale();
  const weekday = new Intl.DateTimeFormat(locale, { weekday: 'short', timeZone: 'UTC' });
  const spoken = new Intl.DateTimeFormat(locale, { weekday: 'long', month: 'long', day: 'numeric', timeZone: 'UTC' });

  return (
    <nav aria-label={t('week')}>
      <ol className="grid auto-cols-fr grid-flow-col pt-2.5">
        {[-6, -5, -4, -3, -2, -1, 0, 1, 2].map((offset) => {
          const date = shiftDay(today, offset);
          const noon = new Date(`${date}T12:00:00Z`);
          const worn = wears.find((wear) => wear.local_date === date)?.outfit;
          // The newest plan of the day counts.
          const planned = offset <= 0 ? undefined : ahead.filter((row) => row.suggested_for === date && isOpenPlan(row)).at(-1)?.outfit;
          const shown = offset > 0 ? planned : worn;
          const picture = shown && pictureOf(shown);
          const href = offset > 0 ? `/dashboard/plan?date=${date}` : worn ? `/dashboard/outfits/${worn.id}` : offset < 0 ? `/dashboard/suggest?date=${date}` : null;
          const label = t(offset > 0 ? (planned ? 'dayPlanned' : 'dayPlan') : worn ? 'dayWorn' : offset < 0 ? 'dayLog' : 'dayAhead', { date: spoken.format(noon) });
          const content = (
            <>
              <span className="text-label uppercase">{weekday.format(noon)}</span>
              <span className={cn('text-label', offset === 0 && 'font-bold')}>{noon.getUTCDate()}</span>
              <span className="relative mt-1 grid h-[60px] w-10 place-items-center">
                {picture || (offset < 0 ? (
                  <Plus aria-hidden="true" className="h-3.5 w-3.5 text-muted-foreground" />
                ) : (
                  <>
                    <Silhouette className={offset === 0 ? 'text-foreground' : 'text-muted-foreground opacity-60'} />
                    {offset > 0 && <Plus aria-hidden="true" className="absolute bottom-0 right-0 h-3.5 w-3.5 rounded-full bg-background text-foreground" />}
                  </>
                ))}
              </span>
            </>
          );
          const style = cn('flex w-full flex-col items-center border-b-2 border-transparent pb-0.5', offset === 0 && 'border-highlight text-highlight');
          return (
            <li key={date} className={ROOM[offset]} data-date={date} aria-current={offset === 0 ? 'date' : undefined}>
              {href ? (
                <Link href={href} aria-label={label} className={style}>{content}</Link>
              ) : (
                <div className={style}><span className="sr-only">{label}</span>{content}</div>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
