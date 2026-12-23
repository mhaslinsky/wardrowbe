'use client';

import { useId, useState } from 'react';
import Link from 'next/link';
import { MoreHorizontal } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { clothesClass, CUT_OUT, PiecePlate, Tile } from '@/components/look/tile';
import { garmentImageUrl } from '@/lib/garment-image';
import type { ConsideringEntry } from '@/lib/hooks/use-considering';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { Item } from '@/lib/types';
import { cn } from '@/lib/utils';

// A background removed onto a color, or before cut-outs were stored see-through, is a flat
// picture: only the record says it was cut out.
export function isCutOut(item: Item) {
  return !!item.original_image_path || item.photo_redraw?.selected === 'redrawn';
}

export function formatPrice(price: string, currency: string, locale: string) {
  return new Intl.NumberFormat(locale, { style: 'currency', currency, maximumFractionDigits: 2 }).format(Number(price));
}

export function WishTile({ entry, children }: { entry: ConsideringEntry; children: React.ReactNode }) {
  const t = useTranslations('wardrobe.considering');
  const locale = useLocale();
  const typeLabel = useTypeLabel();
  const panelId = useId();
  const [open, setOpen] = useState(false);
  // The actions stay mounted once opened, so a paid check's answer survives closing them.
  const [opened, setOpened] = useState(false);
  const { item } = entry;
  const name = item.name || t('unnamed');
  const image = garmentImageUrl(item, 'card');
  const href = `/dashboard/considering/${item.id}`;
  const cutOut = isCutOut(item);
  const note = entry.state === 'passed'
    ? entry.passed_reason
    : item.notes?.split('\n').map((line) => line.trim()).find(Boolean);

  return (
    <Tile
      brand={item.brand}
      name={name}
      href={href}
      heading
      className="lg:px-0"
      linkClassName="lg:min-h-0"
      captionClassName="lg:[&_p]:text-[18px] lg:[&_p]:leading-[23px]"
      photo={
        <PiecePlate
          className="lg:aspect-[18/25]"
          paper={!cutOut && !!image}
          fallback={item.type && item.type !== 'unknown' ? typeLabel(item.type) : null}
          picture={image ? (
            <img src={image} alt={name} className={cn('absolute inset-0 h-full w-full object-contain', cutOut && [clothesClass(image), CUT_OUT])} />
          ) : null}
        >
          {/* For pointers only: the name below is the keyboard way to the same page. */}
          <Link href={href} tabIndex={-1} aria-hidden className="absolute inset-0" />
        </PiecePlate>
      }
      action={
        <button
          type="button"
          aria-label={t('pieceMenu', { name })}
          aria-expanded={open}
          aria-controls={opened ? panelId : undefined}
          onClick={() => { setOpened(true); setOpen(!open); }}
          className="flex h-11 w-11 shrink-0 items-center justify-center"
        >
          <MoreHorizontal aria-hidden className="h-5 w-5" />
        </button>
      }
    >
      <div className="space-y-1">
        {(entry.price !== null || entry.planned_size) && (
          <p className="flex flex-wrap items-baseline gap-x-3">
            {entry.price !== null && (
              <span className="text-text lg:text-[20px]">
                {formatPrice(entry.price, entry.currency, locale)}
              </span>
            )}
            {entry.planned_size && (
              <span className="line-clamp-2 text-label text-muted-foreground">{t('size')}: <span>{entry.planned_size}</span></span>
            )}
          </p>
        )}
        {note && (
          <p className={cn('text-text text-muted-foreground', entry.state === 'passed' ? 'whitespace-pre-wrap break-words' : 'truncate')}>
            {note}
          </p>
        )}
      </div>
      {opened && (
        <div
          id={panelId}
          hidden={!open}
          className="mt-2 space-y-2 [&_button]:h-auto [&_button]:min-h-11 [&_button]:max-w-full [&_button]:whitespace-normal"
        >
          {children}
        </div>
      )}
    </Tile>
  );
}
