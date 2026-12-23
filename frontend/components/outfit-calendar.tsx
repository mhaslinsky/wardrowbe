'use client';

import { useMemo } from 'react';
import { eachDayOfInterval, endOfMonth, getDay, startOfMonth } from 'date-fns';
import { useLocale, useTranslations } from 'next-intl';
import { DayPicture } from '@/components/look/month/day-picture';
import { useUserToday } from '@/lib/hooks/use-user';
import type { CalendarSuggestion, WearEntry } from '@/lib/hooks/use-wears';
import { buildCalendarIndicators } from '@/lib/outfits/calendar-indicators';
import { cn, formatDate, formatDateKey } from '@/lib/utils';

interface OutfitCalendarProps {
  year: number;
  month: number;
  suggestions: CalendarSuggestion[];
  wears: WearEntry[];
  selectedDay: string | null;
  onSelectDay: (day: string) => void;
}

export function OutfitCalendar({ year, month, suggestions, wears, selectedDay, onSelectDay }: OutfitCalendarProps) {
  const t = useTranslations('outfits.calendar');
  const history = useTranslations('history');
  const locale = useLocale();
  const todayKey = useUserToday()();

  const indicators = useMemo(() => buildCalendarIndicators(suggestions, []), [suggestions]);
  const wearsByDay = useMemo(() => {
    const byDay = new Map<string, WearEntry[]>();
    for (const wear of wears) byDay.set(wear.local_date, [...(byDay.get(wear.local_date) ?? []), wear]);
    return byDay;
  }, [wears]);

  // Sunday first; the days of the months beside this one stay blank.
  const first = startOfMonth(new Date(year, month - 1, 1));
  const cells: (Date | null)[] = [
    ...Array.from({ length: getDay(first) }, () => null),
    ...eachDayOfInterval({ start: first, end: endOfMonth(first) }),
  ];
  const weeks = Array.from({ length: Math.ceil(cells.length / 7) }, (_, week) =>
    Array.from({ length: 7 }, (__, weekday) => cells[week * 7 + weekday] ?? null));

  return (
    <div className="w-full">
      <div aria-hidden="true" className="grid grid-cols-7 pb-1 text-center text-label font-semibold uppercase text-muted-foreground">
        {Array.from({ length: 7 }, (_, weekday) => (
          // 4 January 2026 is a Sunday.
          <span key={weekday}>{formatDate(new Date(2026, 0, 4 + weekday), locale, { weekday: 'narrow' })}</span>
        ))}
      </div>
      {weeks.map((week, row) => {
        const tall = week.some((day) => day && wearsByDay.has(formatDateKey(day)));
        return (
          <div key={row} className="grid grid-cols-7">
            {week.map((day, weekday) => {
              if (!day) return <span key={weekday} />;
              const key = formatDateKey(day);
              const worn = wearsByDay.get(key) ?? [];
              const marks = indicators.get(key);
              const chosen = key === selectedDay;
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => onSelectDay(key)}
                  aria-pressed={chosen}
                  aria-current={key === todayKey ? 'date' : undefined}
                  aria-label={[
                    formatDate(day, locale, { weekday: 'long', month: 'long', day: 'numeric' }),
                    worn.length && history('outfitCount', { count: worn.length }),
                    marks?.scheduled && t('legendScheduled'),
                    marks?.onDemand && t('legendOnDemand'),
                  ].filter(Boolean).join(', ')}
                  className={cn(
                    'flex min-w-0 flex-col items-stretch text-center text-xs leading-6',
                    tall ? 'h-[154px]' : 'h-11',
                    worn.length ? 'font-semibold' : 'text-muted-foreground',
                    chosen && 'bg-highlight-soft text-highlight',
                  )}
                >
                  <span className="flex items-center justify-center gap-0.5">
                    <span className={cn(key === todayKey && 'font-bold text-foreground underline underline-offset-4')}>
                      {day.getDate()}
                    </span>
                    {marks?.scheduled && <span data-mark="scheduled" className="size-1.5 rounded-full bg-foreground" />}
                    {marks?.onDemand && <span data-mark="on-demand" className="size-1.5 rounded-full bg-warning" />}
                  </span>
                  {worn.length > 0 && (
                    <span className={cn('relative mx-px block h-[126px]', chosen && 'outline outline-2 -outline-offset-1 outline-highlight')}>
                      <DayPicture outfit={worn[0].outfit} className="h-full w-full" />
                      {worn.length > 1 && (
                        <span className="absolute bottom-0 right-0 min-w-5 bg-background px-1 text-foreground">{worn.length}</span>
                      )}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        );
      })}
      {indicators.size > 0 && (
        <p className="flex justify-end gap-4 px-4 pt-1 text-xs text-muted-foreground">
          <span className="flex items-center gap-1.5"><span className="size-1.5 rounded-full bg-foreground" />{t('legendScheduled')}</span>
          <span className="flex items-center gap-1.5"><span className="size-1.5 rounded-full bg-warning" />{t('legendOnDemand')}</span>
        </p>
      )}
    </div>
  );
}
