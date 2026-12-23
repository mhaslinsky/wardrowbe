'use client';

import Link from 'next/link';
import { Plus } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import type { WearEntry } from '@/lib/hooks/use-wears';
import { cn } from '@/lib/utils';
import silhouettes from './silhouettes.json';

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

export function WeekStrip({ today, wears }: { today: string; wears: WearEntry[] }) {
  const t = useTranslations('dashboard.today');
  const locale = useLocale();
  const weekday = new Intl.DateTimeFormat(locale, { weekday: 'short', timeZone: 'UTC' });
  const spoken = new Intl.DateTimeFormat(locale, { weekday: 'long', month: 'long', day: 'numeric', timeZone: 'UTC' });

  return (
    <nav aria-label={t('week')}>
      <ol className="grid grid-cols-9 pt-2.5">
        {[-6, -5, -4, -3, -2, -1, 0, 1, 2].map((offset) => {
          const date = shiftDay(today, offset);
          const noon = new Date(`${date}T12:00:00Z`);
          const worn = wears.find((wear) => wear.local_date === date)?.outfit;
          const picture = worn && (worn.card_image_url || worn.items[0]?.thumbnail_url || worn.items[0]?.image_url);
          const href = worn ? `/dashboard/outfits/${worn.id}` : offset < 0 ? `/dashboard/suggest?date=${date}` : null;
          const label = t(worn ? 'dayWorn' : offset < 0 ? 'dayLog' : 'dayAhead', { date: spoken.format(noon) });
          const content = (
            <>
              <span className="text-label uppercase">{weekday.format(noon)}</span>
              <span className={cn('text-label', offset === 0 && 'font-bold')}>{noon.getUTCDate()}</span>
              <span className="mt-1 grid h-[67px] w-9 place-items-center">
                {picture ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={picture} alt="" className="h-full w-full object-cover" />
                ) : offset < 0 ? (
                  <Plus aria-hidden="true" className="h-3.5 w-3.5 text-muted-foreground" />
                ) : (
                  <Silhouette className={offset === 0 ? 'text-foreground' : 'text-muted-foreground opacity-60'} />
                )}
              </span>
            </>
          );
          const style = cn('flex w-full flex-col items-center border-b-2 border-transparent pb-0.5', offset === 0 && 'border-highlight text-highlight');
          return (
            <li key={date} data-date={date} aria-current={offset === 0 ? 'date' : undefined}>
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
