'use client';

import Image from 'next/image';
import Link from 'next/link';
import { ChevronRight } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { clothesClass } from '@/components/look/tile';
import { StarRatingDisplay } from '@/components/shared/star-rating';
import { garmentImageUrl } from '@/lib/garment-image';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { OutfitItem } from '@/lib/types';
import { formatDate, parseDateString } from '@/lib/utils';
import { DayPicture } from './day-picture';

export interface DayEntry {
  key: string;
  outfit: Outfit;
  rating: number | null;
  /** Said of an outfit that was suggested for the day and not worn. */
  planned?: string;
}

export function DayOutfit({ day, entry }: { day: string; entry: DayEntry }) {
  const title = useOutfitTitle();
  const month = useTranslations('history.month');
  const locale = useLocale();
  const date = formatDate(parseDateString(day), locale, { weekday: 'long', month: 'short', day: 'numeric' });
  return (
    <li>
      <Link href={`/dashboard/outfits/${entry.outfit.id}`} className="grid h-[148px] grid-cols-[116px_minmax(0,1fr)_20px] items-center gap-4 pr-4">
        <DayPicture outfit={entry.outfit} piecesOnly={!!entry.planned} className="h-[142px] w-[116px]" />
        <span className="min-w-0">
          <span className="block text-xs text-muted-foreground">
            {entry.planned ? `${date} · ${entry.planned}` : date}
          </span>
          <span className="mb-2 mt-1 line-clamp-2 break-words text-xl font-semibold leading-6">
            {title(entry.outfit)}
          </span>
          {entry.rating === null ? (
            <span className="block text-sm text-muted-foreground">{month('notRated')}</span>
          ) : (
            <StarRatingDisplay value={entry.rating} starClassName="size-5" />
          )}
        </span>
        <ChevronRight aria-hidden="true" className="size-5" />
      </Link>
    </li>
  );
}

export function MostWorn({ items }: { items: OutfitItem[] }) {
  const t = useTranslations('history.month');
  const typeLabel = useTypeLabel();
  return (
    <section>
      <h2 className="px-4 pb-2 pt-3 text-label uppercase text-muted-foreground">{t('mostWorn')}</h2>
      <ul className="flex overflow-x-auto bg-plate">
        {items.map((item) => {
          const picture = garmentImageUrl(item, 'small');
          const name = item.name || typeLabel(item.type);
          return (
            <li key={item.id} className="w-1/4 shrink-0">
              <Link href={`/dashboard/wardrobe?item=${item.id}`} aria-label={name} className="relative block h-28">
                {picture ? (
                  <Image unoptimized src={picture} alt="" fill className={`${clothesClass(picture)} object-contain p-2`} />
                ) : (
                  <span className="flex h-full items-center justify-center p-1 text-center text-xs text-plate-foreground">{name}</span>
                )}
              </Link>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
