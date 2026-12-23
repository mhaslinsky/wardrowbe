'use client';

import Image from 'next/image';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { isWatch } from '@/components/look/build/pieces';
import { clothesClass } from '@/components/look/tile';
import { garmentImageUrl } from '@/lib/garment-image';
import { ITEM_ROLE } from '@/lib/generated/garment-vocabulary';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { OutfitItem } from '@/lib/types';
import { cn } from '@/lib/utils';

export const SMALL_ROLES = new Set(['socks', 'accessory', 'neckwear', 'underwear']);

function Piece({ item, rideAlong, small, className }: {
  item: OutfitItem;
  rideAlong: boolean;
  small?: boolean;
  className?: string;
}) {
  const typeLabel = useTypeLabel();
  const t = useTranslations('outfits');
  const src = garmentImageUrl(item, 'card');
  // "Accessories" does not fit under a small tile, and a watch strap has a shorter name.
  const kind = item.type === 'accessories' && isWatch(item) ? t('detail.band') : typeLabel(item.type);
  return (
    <Link
      href={`/dashboard/wardrobe?item=${item.id}`}
      className={cn('flex min-h-11 min-w-0 flex-col items-center p-1 text-center text-plate-foreground', className)}
    >
      <span className={cn('relative block w-full flex-1', small ? 'min-h-12' : 'min-h-16')}>
        {src && <Image src={src} alt={item.name || typeLabel(item.type)} fill className={`${clothesClass(src)} object-contain mix-blend-multiply`} sizes="(max-width: 640px) 36vw, 220px" />}
      </span>
      {!src && item.name && <span className="sr-only">{item.name}</span>}
      <span className="line-clamp-2 w-full break-words text-label font-semibold tracking-normal">{kind}</span>
      {item.needs_wash && <span className="text-label">{t('cards.inTheWash')}</span>}
      {rideAlong && <span className="text-label font-normal">{t('record.rideAlong')}</span>}
    </Link>
  );
}

/** `column` stands beside a picture and scrolls; `grid` is what shows when there is none. */
export function OutfitPieces({ items, rideAlongIds, layout }: {
  items: OutfitItem[];
  rideAlongIds: string[];
  layout: 'column' | 'grid';
}) {
  const t = useTranslations('outfits.detail');
  const small = items.filter((item) => SMALL_ROLES.has(ITEM_ROLE[item.type]));
  const main = items.filter((item) => !small.includes(item));
  const tile = (item: OutfitItem, isSmall: boolean, className?: string) => (
    <Piece key={item.id} item={item} small={isSmall} className={className} rideAlong={rideAlongIds.includes(item.id)} />
  );

  return (
    <div
      role="group"
      aria-label={t('items', { count: items.length })}
      data-layout={layout}
      className={cn('bg-plate', layout === 'column' ? 'absolute inset-0 flex flex-col overflow-y-auto' : 'grid')}
    >
      {layout === 'column' ? (
        main.map((item) => tile(item, false, 'min-h-24 flex-1 shrink-0'))
      ) : (
        <div className="grid grid-cols-2 sm:grid-cols-3">{main.map((item) => tile(item, false, 'aspect-square'))}</div>
      )}
      {small.length > 0 && <div className="flex shrink-0 overflow-x-auto">{small.map((item) => tile(item, true, 'min-w-11 flex-1'))}</div>}
    </div>
  );
}
