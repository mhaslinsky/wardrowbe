'use client';

import { useEffect, useRef, useState } from 'react';
import Image from 'next/image';
import Link from 'next/link';
import { useLocale, useTranslations } from 'next-intl';
import { LIST_BLEED, listColumns } from '@/components/look/list-grid';
import { DayPicture } from '@/components/look/month/day-picture';
import { clothesClass, CUT_OUT, PiecePlate, Tile } from '@/components/look/tile';
import { HEADING, WORD_BUTTON } from '@/components/settings/rows';
import { garmentImageUrl } from '@/lib/garment-image';
import { usePreferences } from '@/lib/hooks/use-preferences';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { useTripOutfits, useTripPieces, type Trip } from '@/lib/hooks/use-trips';
import { displayValue, tempSymbol } from '@/lib/temperature';
import { cn, formatShortDate, parseDateString } from '@/lib/utils';

const DAY_PICTURE = 'aspect-[3/4] w-full';
const NOTE = 'text-label font-normal tracking-normal text-muted-foreground';

// 44 px tall for touch, while the note stays right under a one-line name.
const TILE_LINK = "relative min-h-0 after:absolute after:inset-x-0 after:top-0 after:h-11 after:content-['']";

/** Turns true once the element comes near the screen, and stays so. */
function useNear() {
  const ref = useRef<HTMLElement>(null);
  const [near, setNear] = useState(false);
  useEffect(() => {
    if (near || !ref.current) return;
    const observer = new IntersectionObserver(
      (entries) => { if (entries.some((entry) => entry.isIntersecting)) setNear(true); },
      { rootMargin: '400px' },
    );
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, [near]);
  return { ref, near };
}

export function TripSection({ trip, busy, onDelete }: { trip: Trip; busy: boolean; onDelete: () => void }) {
  const t = useTranslations('trips');
  const common = useTranslations('common');
  const locale = useLocale();
  const typeLabel = useTypeLabel();
  const { data: preferences } = usePreferences();
  // Unknown until they load: a guess would show the wrong degrees for a moment.
  const unit = preferences && (preferences.temperature_unit === 'fahrenheit' ? 'fahrenheit' : 'celsius');
  const { ref, near } = useNear();
  const { found: outfits, settled } = useTripOutfits(trip, near);
  const held = new Map(Array.from(outfits.values()).flatMap((outfit) => outfit.items.map((item) => [item.id, item] as const)));
  // A trip can pack another sock than a reused outfit holds, and a day's outfit can be deleted.
  const others = useTripPieces(settled ? trip.packing.flatMap(({ item_id }) => (held.has(item_id) ? [] : [item_id])) : [], near);
  const dates = new Intl.DateTimeFormat(locale, { month: 'short', day: 'numeric', year: 'numeric' })
    .formatRange(parseDateString(trip.start_date), parseDateString(trip.end_date));

  return (
    <section ref={ref}>
      <div className="flex items-center justify-between gap-4 border-t py-2">
        <div className="min-w-0">
          <h2 className="break-words text-xl font-semibold leading-6">{trip.destination}</h2>
          <p className="text-sm text-muted-foreground">{dates}</p>
        </div>
        <button type="button" className={cn(WORD_BUTTON, 'min-w-11 shrink-0 justify-end text-destructive')} disabled={busy} onClick={onDelete}>
          {common('delete')}
        </button>
      </div>
      <ul className={cn(listColumns(3), LIST_BLEED)}>
        {trip.days.map((day) => {
          const outfit = day.outfit_id ? outfits.get(day.outfit_id) : undefined;
          const href = day.outfit_id ? `/dashboard/outfits/${day.outfit_id}` : undefined;
          const picture = outfit
            ? <DayPicture outfit={outfit} piecesOnly className={DAY_PICTURE} />
            : <span className={cn('flex items-center justify-center bg-plate text-text text-plate-foreground', DAY_PICTURE)}>{!href && t('noOutfit')}</span>;
          return (
            <Tile
              key={day.date}
              across={3}
              name={formatShortDate(day.date, locale)}
              href={href}
              linkClassName={TILE_LINK}
              photo={href ? <Link href={href} tabIndex={-1} aria-hidden>{picture}</Link> : picture}
            >
              {unit && <p className={NOTE}>{t('temperature', { low: displayValue(day.low, unit), high: displayValue(day.high, unit), unit: tempSymbol(unit) })}</p>}
              <p className={NOTE}>{t(day.weather_source)}</p>
            </Tile>
          );
        })}
      </ul>
      <h3 className={cn(HEADING, 'pb-2 pt-4')}>{t('packing')}</h3>
      <ul className={cn(listColumns(3), LIST_BLEED)}>
        {trip.packing.map((item) => {
          const piece = held.get(item.item_id) ?? others.get(item.item_id);
          const image = garmentImageUrl(piece, 'card');
          const href = `/dashboard/wardrobe?item=${item.item_id}`;
          return (
            <Tile
              key={item.item_id}
              across={3}
              name={item.name || t('unnamed')}
              href={href}
              linkClassName={TILE_LINK}
              photo={
                <Link href={href} tabIndex={-1} aria-hidden>
                  <PiecePlate
                    className="aspect-[137/128] lg:aspect-square"
                    fallback={piece && typeLabel(piece.type)}
                    picture={image && <Image src={image} alt="" fill className={cn(clothesClass(image), CUT_OUT, 'p-2')} sizes="(min-width: 1024px) 20vw, 33vw" />}
                  />
                </Link>
              }
            >
              <p className={NOTE}>{t('quantity', { count: item.count, days: item.days_worn })}</p>
            </Tile>
          );
        })}
      </ul>
    </section>
  );
}
