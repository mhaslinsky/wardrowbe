'use client';

import Link from 'next/link';
import { Droplets } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { DayPicture } from '@/components/look/month/day-picture';
import { StarRatingDisplay } from '@/components/shared/star-rating';
import { Checkbox } from '@/components/ui/checkbox';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import { cn } from '@/lib/utils';

export type ListedOutfit = Pick<Outfit, 'id' | 'name' | 'occasion' | 'card_image_url'> & {
  pieces: Outfit['items'];
  rating: number | null;
  wears: unknown[];
};

export function OutfitTile({ outfit, across, selecting, selected, onSelect }: {
  outfit: ListedOutfit;
  across: 2 | 3;
  selecting: boolean;
  selected: boolean;
  onSelect: (id: string, checked: boolean) => void;
}) {
  const t = useTranslations('outfits.cards');
  const name = useOutfitTitle()(outfit as unknown as Outfit);
  const dirty = outfit.pieces.filter((piece) => piece.needs_wash).length;
  const picture = (
    <DayPicture
      outfit={{ ...outfit, items: outfit.pieces } as unknown as Outfit}
      fit="contain"
      className="aspect-[3/4] w-full"
    />
  );
  const href = `/dashboard/outfits/${outfit.id}`;

  return (
    <li className={cn('relative flex min-w-0 flex-col pb-4', selected && 'bg-highlight-soft')}>
      {/* For touch and mouse; keyboards use the name and the checkbox. */}
      {selecting ? (
        <div className="cursor-pointer" onClick={() => onSelect(outfit.id, !selected)}>{picture}</div>
      ) : (
        <Link href={href} tabIndex={-1} aria-hidden>{picture}</Link>
      )}
      {selecting && (
        <label className="absolute left-0 top-0 flex h-11 w-11 items-center justify-center">
          <Checkbox
            checked={selected}
            aria-label={name}
            onCheckedChange={(checked) => onSelect(outfit.id, checked === true)}
            className="bg-background"
          />
        </label>
      )}
      <div className={cn('flex flex-col gap-0.5 pt-2', across === 3 ? 'px-2' : 'px-4')}>
        <p className="break-words text-text font-semibold leading-[19px]">
          {selecting ? (
            <span className="line-clamp-2">{name}</span>
          ) : (
            // The link is taller than the text, which would show part of a third line if it did the clamping.
            <Link href={href} className="block min-h-11"><span className="line-clamp-2">{name}</span></Link>
          )}
        </p>
        <p className="text-label font-normal tracking-normal text-muted-foreground">
          {t('wearCount', { count: outfit.wears.length })}
        </p>
        {outfit.rating !== null && (
          <div className="[&_svg.fill-yellow-400]:fill-current [&_svg.fill-yellow-400]:text-highlight">
            <StarRatingDisplay value={outfit.rating} />
          </div>
        )}
        {dirty > 0 && (
          <p className="flex items-center gap-1 text-label font-normal tracking-normal text-muted-foreground">
            <Droplets aria-hidden className="h-3 w-3" />
            {t('piecesInWash', { count: dirty })}
          </p>
        )}
      </div>
    </li>
  );
}
