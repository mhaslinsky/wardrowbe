'use client';

import Link from 'next/link';
import { Droplets } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { DayPicture } from '@/components/look/month/day-picture';
import { PICTURE_ASPECT } from '@/components/look/outfit/picture-frame';
import { Tile } from '@/components/look/tile';
import { StarRatingDisplay } from '@/components/shared/star-rating';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import { cn } from '@/lib/utils';

export type ListedOutfit = Pick<Outfit, 'id' | 'name' | 'occasion' | 'card_image_choice' | 'card_image_url'> & {
  pieces: Outfit['items'];
  rating: number | null;
  /** Left out where the count is not known. */
  wears?: unknown[];
};

export function OutfitTile({ outfit, across, selecting = false, selected = false, onSelect, children }: {
  outfit: ListedOutfit;
  across: 2 | 3;
  selecting?: boolean;
  selected?: boolean;
  onSelect?: (id: string, checked: boolean) => void;
  /** An action under the words, in line with those of the tiles beside it. */
  children?: React.ReactNode;
}) {
  const t = useTranslations('outfits.cards');
  const name = useOutfitTitle()(outfit as unknown as Outfit);
  const dirty = outfit.pieces.filter((piece) => piece.needs_wash).length;
  const picture = (
    <DayPicture
      outfit={{ ...outfit, items: outfit.pieces } as unknown as Outfit}
      fit="contain"
      className={cn(PICTURE_ASPECT, 'w-full')}
    />
  );
  const href = `/dashboard/outfits/${outfit.id}`;

  return (
    <Tile
      across={across}
      selected={selected}
      check={selecting ? (checked) => onSelect?.(outfit.id, checked) : undefined}
      name={name}
      href={selecting ? undefined : href}
      className={cn('gap-0.5', children && 'flex-1')}
      // For touch and mouse; keyboards use the name and the checkbox.
      photo={selecting ? (
        <div className="cursor-pointer" onClick={() => onSelect?.(outfit.id, !selected)}>{picture}</div>
      ) : (
        <Link href={href} tabIndex={-1} aria-hidden>{picture}</Link>
      )}
    >
      {outfit.wears && (
        <p className="text-label font-normal tracking-normal text-muted-foreground">
          {t('wearCount', { count: outfit.wears.length })}
        </p>
      )}
      {outfit.rating !== null && (
        <StarRatingDisplay value={outfit.rating} />
      )}
      {dirty > 0 && (
        <p className="flex items-center gap-1 text-label font-normal tracking-normal text-muted-foreground">
          <Droplets aria-hidden className="h-3 w-3" />
          {t('piecesInWash', { count: dirty })}
        </p>
      )}
      {children && <div className="mt-auto pt-2">{children}</div>}
    </Tile>
  );
}
