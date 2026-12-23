'use client';

import { useTranslations } from 'next-intl';
import { StarRatingInput } from '@/components/shared/star-rating';
import { cn } from '@/lib/utils';

/** Five stars at thumb size; a tap saves. Their look is set from outside the shared row. */
export function OutfitStars({ rating, disabled, onRate }: {
  rating: number | null;
  disabled: boolean;
  onRate: (rating: number) => void;
}) {
  const t = useTranslations('outfits.detail');
  return (
    <fieldset
      aria-label={t('yourRating')}
      disabled={disabled}
      className={cn(
        '-mr-3 min-w-0 [&>div]:gap-0 [&_button]:grid [&_button]:h-11 [&_button]:w-11 [&_button]:place-items-center',
        '[&_svg]:[stroke-width:1.3] [&_svg.fill-yellow-400]:fill-current',
        rating === null ? '[&_svg]:text-muted-foreground' : '[&_svg]:text-highlight',
      )}
    >
      <StarRatingInput value={rating ?? 0} starClassName="h-5 w-5" onChange={(next) => { if (next !== rating) onRate(next); }} />
    </fieldset>
  );
}
