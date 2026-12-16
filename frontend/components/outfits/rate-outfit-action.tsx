'use client';

import { useState } from 'react';
import { useLocale, useTranslations } from 'next-intl';
import { Star } from 'lucide-react';
import { FeedbackDialog, type FeedbackTarget } from '@/components/feedback-dialog';
import { Button } from '@/components/ui/button';
import { formatDate } from '@/lib/utils';

export function RateOutfitAction({ outfit, showWearDate = false }: {
  outfit: FeedbackTarget;
  showWearDate?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const history = useTranslations('history.card');
  const detail = useTranslations('outfits.detail');
  const locale = useLocale();
  const wornAt = outfit.feedback?.worn_at;
  if (!wornAt) return null;

  const rated = Boolean(outfit.feedback?.rating);
  const label = showWearDate
    ? detail(rated ? 'updateWearRating' : 'rateWear', {
        date: formatDate(wornAt, locale, { month: 'short', day: 'numeric', year: 'numeric' }),
      })
    : history(rated ? 'update' : 'rate');

  return <>
    <Button type="button" variant="outline" size="sm" onClick={() => setOpen(true)}>
      <Star className="h-3 w-3 mr-1" aria-hidden="true" />
      {label}
    </Button>
    {open && <FeedbackDialog outfit={outfit} open onClose={() => setOpen(false)} />}
  </>;
}
