'use client';

import Image from 'next/image';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { TILE_GAP } from '@/components/look/list-grid';
import { clothesClass, CUT_OUT, PiecePlate, Tile } from '@/components/look/tile';
import { WORD_BUTTON } from '@/components/settings/rows';
import type { InspirationLook } from '@/lib/hooks/use-inspiration';
import { useColorLabel, useFitLabel, usePatternLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { cn } from '@/lib/utils';

const NOTE = 'text-label font-normal tracking-normal text-muted-foreground';

function plate(image: string | undefined, fallback?: string) {
  return (
    <PiecePlate
      className="lg:aspect-square"
      fallback={fallback}
      picture={image && <Image unoptimized src={image} alt="" fill className={cn(clothesClass(image), CUT_OUT)} />}
    />
  );
}

/** The inspiration photo, with the person's own pieces beside or below it. */
export function LookSection({ look, busy, onDelete }: { look: InspirationLook; busy: boolean; onDelete: () => void }) {
  const t = useTranslations('inspiration');
  const common = useTranslations('common');
  const colorLabel = useColorLabel();
  const typeLabel = useTypeLabel();
  const fitLabel = useFitLabel();
  const patternLabel = usePatternLabel();
  const added = look.items.filter((item) => !look.slots.some((slot) => slot.item_id === item.id));

  return (
    <article>
      <div className="flex items-center justify-between gap-4 border-t py-1">
        {look.outfit_id !== null && (
          <Link className={WORD_BUTTON} href={`/dashboard/outfits/${look.outfit_id ?? look.id}`}>{t('open')}</Link>
        )}
        <button type="button" className={cn(WORD_BUTTON, 'ml-auto min-w-11 justify-end text-destructive')} disabled={busy} onClick={onDelete}>
          {common('delete')}
        </button>
      </div>
      <div className="-mx-4 grid gap-1.5 sm:-mx-6 lg:mx-0 lg:grid-cols-[minmax(0,5fr)_minmax(0,8fr)] lg:items-start">
        <Image unoptimized width={800} height={800} src={look.image_url} alt={t('photoAlt')} className="max-h-[70svh] w-full bg-muted object-contain" />
        <ul className={cn('grid grid-cols-2 lg:grid-cols-3', TILE_GAP)}>
          {look.slots.map((slot, index) => {
            const item = look.items.find((candidate) => candidate.id === slot.item_id);
            const description = [colorLabel(slot.color), typeLabel(slot.type), fitLabel(slot.fit), patternLabel(slot.pattern)].join(', ');
            return (
              <Tile key={index} name={item?.name ?? description} photo={plate(item?.image_url, item ? undefined : typeLabel(slot.type))}>
                {item && <p className={NOTE}>{description}</p>}
                <p className={cn(NOTE, slot.no_match && 'font-semibold text-destructive')}>
                  {slot.no_match ? t('noMatch') : t('strength', { value: Math.round(slot.match_strength * 100) })}
                </p>
              </Tile>
            );
          })}
          {added.map((item) => (
            <Tile key={item.id} name={item.name} photo={plate(item.image_url)}>
              <p className={NOTE}>{t('baseLayer')}</p>
            </Tile>
          ))}
        </ul>
      </div>
    </article>
  );
}
