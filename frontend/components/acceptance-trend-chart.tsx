'use client';

import { useLocale, useTranslations } from 'next-intl';
import { BarRow } from '@/components/look/numbers';
import type { AcceptanceRateTrend } from '@/lib/hooks/use-analytics';
import { formatDate } from '@/lib/utils';

const PERIOD_OPTIONS: Intl.DateTimeFormatOptions = { month: 'short', day: 'numeric' };

// The server's rate leaves out suggestions nobody answered.
const shareWorn = ({ accepted, total }: AcceptanceRateTrend) => (total > 0 ? accepted / total : 0);

export function AcceptanceTrendChart({ data }: { data: AcceptanceRateTrend[] }) {
  const t = useTranslations('analytics');
  const locale = useLocale();
  const maxTotal = Math.max(...data.map((week) => week.total), 1);

  return (
    <ul className="pt-2">
      {data.map((week) => (
        <BarRow
          key={week.period_start}
          label={formatDate(week.period_start, locale, PERIOD_OPTIONS)}
          value={week.total > 0 ? `${week.total} · ${t('percent', { value: (shareWorn(week) * 100).toFixed(0) })}` : '0'}
          share={week.total / maxTotal}
          filled={shareWorn(week)}
        />
      ))}
    </ul>
  );
}
