'use client';

import { useId, useState } from 'react';
import Link from 'next/link';
import { MoreHorizontal } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { PieceCaption } from '@/components/look/piece-caption';
import { garmentImageUrl } from '@/lib/garment-image';
import type { ConsideringEntry } from '@/lib/hooks/use-considering';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { Item } from '@/lib/types';
import { cn } from '@/lib/utils';

// A removed background is stored flattened onto white, so only the record says it was cut out.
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
    <li className="flex min-w-0 flex-col pb-4">
      <div className={cn('relative aspect-[103/113] lg:aspect-[18/25]', cutOut || !image ? 'bg-plate' : 'bg-photo-paper')}>
        {image ? (
          <img src={image} alt={name} className={cn('absolute inset-0 h-full w-full object-contain', cutOut && 'p-3 mix-blend-multiply')} />
        ) : (
          item.type && item.type !== 'unknown' && (
            <div className="flex h-full items-center justify-center text-text text-photo-ink">{typeLabel(item.type)}</div>
          )
        )}
        {/* For pointers only: the name below is the keyboard way to the same page. */}
        <Link href={href} tabIndex={-1} aria-hidden className="absolute inset-0" />
      </div>
      <div className="flex items-start gap-1 pl-4 pt-2 lg:pl-0 lg:pt-3">
        <PieceCaption
          className="flex-1 lg:[&_p]:text-[18px] lg:[&_p]:leading-[23px]"
          brand={item.brand}
          name={<span role="heading" aria-level={2}><Link href={href} className="flex min-h-11 items-center lg:min-h-0">{name}</Link></span>}
        />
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
      </div>
      <div className="space-y-1 px-4 lg:px-0">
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
          className="mt-2 space-y-2 px-4 lg:px-0 [&_button]:h-auto [&_button]:min-h-11 [&_button]:max-w-full [&_button]:whitespace-normal"
        >
          {children}
        </div>
      )}
    </li>
  );
}
