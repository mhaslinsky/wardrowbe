'use client';

import { Star } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { RATING_STARS } from '@/lib/rating';
import { cn } from '@/lib/utils';

/** Five stars at thumb size; a tap saves. */
export function OutfitStars({ rating, disabled, onRate }: {
  rating: number | null;
  disabled: boolean;
  onRate: (rating: number) => void;
}) {
  const t = useTranslations('common');
  const detail = useTranslations('outfits.detail');
  return (
    <div role="group" aria-label={detail('yourRating')} className={cn('-mr-3 flex', rating === null ? 'text-muted-foreground' : 'text-highlight')}>
      {RATING_STARS.map((star) => (
        <button
          key={star}
          type="button"
          aria-label={t('rateStars', { count: star })}
          aria-pressed={star === rating}
          disabled={disabled}
          onClick={() => { if (star !== rating) onRate(star); }}
          className="grid h-11 w-11 place-items-center rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <Star aria-hidden="true" strokeWidth={1.3} className={cn('h-5 w-5', rating !== null && star <= rating && 'fill-current')} />
        </button>
      ))}
    </div>
  );
}
