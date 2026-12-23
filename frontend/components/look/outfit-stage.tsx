'use client';

import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useCallback, useEffect, useState } from 'react';
import { measureInks, PHOTO_TEXT, type Corner, type Ink } from '@/components/look/photo-tone';
import { useOutfitPreview } from '@/lib/hooks/use-outfit-preview';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { Outfit } from '@/lib/hooks/use-outfits';

export interface StageLook {
  outfit: Outfit;
  /** Which one this is, shown above the name. */
  label: string;
}

const TEXT_BUTTON = 'flex min-h-11 items-center text-label uppercase underline underline-offset-4';
// The pieces on their plate are light in both modes.
const PLATE: Record<Corner, Ink> = { tl: 'dark', tr: 'dark', bl: 'dark', br: 'dark' };

// Only a tap draws: each drawing costs money.
function Picture({ outfit, front, onImage }: { outfit: Outfit; front: boolean; onImage?: (image: HTMLImageElement | null) => void }) {
  const t = useTranslations('dashboard.today');
  const preview = useTranslations('outfits.preview');
  const title = useOutfitTitle()(outfit);
  const typeLabel = useTypeLabel();
  const { preview: saved, pending, error, missingPhoto, draw } = useOutfitPreview(outfit.id);
  // The card's chosen picture, such as the person's own photo, comes before a drawn one.
  const source = outfit.card_image_url || (saved ? saved.medium_url || saved.image_url : null);
  const [loaded, setLoaded] = useState<HTMLImageElement | null>(null);
  useEffect(() => { onImage?.(source && loaded ? loaded : null); }, [source, loaded, onImage]);

  if (source) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img src={source} alt={t('pictureOf', { name: title })} draggable={false} onLoad={(event) => setLoaded(event.currentTarget)} className="h-full w-full object-cover object-top" />
    );
  }
  return (
    <div className="flex h-full w-full flex-col items-center gap-1 bg-plate px-3 pb-28 pt-24 text-photo-ink">
      <ul className={`grid min-h-0 w-full flex-1 auto-rows-fr gap-2 ${outfit.items.length > 4 ? 'grid-cols-3' : 'grid-cols-2'}`}>
        {outfit.items.map((item) => {
          const piece = item.medium_url || item.image_url || item.thumbnail_url;
          return (
            <li key={item.id} className="grid min-h-0 min-w-0 grid-rows-1 place-items-center">
              {piece ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={piece} alt={item.name || typeLabel(item.type)} className="h-full w-full object-contain" />
              ) : (
                <span className="text-center text-label">{item.name || typeLabel(item.type)}</span>
              )}
            </li>
          );
        })}
      </ul>
      {front && (
        <div className="flex flex-col items-center text-center">
          <button type="button" className={TEXT_BUTTON} disabled={pending} onClick={() => draw()}>
            {pending ? preview('drawing') : preview('see')}
          </button>
          {pending && <p role="status" className="sr-only">{preview('drawing')}</p>}
          {missingPhoto && <Link className={TEXT_BUTTON} href="/dashboard/settings#preview-photo">{preview('addPhoto')}</Link>}
          {error && <p role="alert" className="text-text">{preview('failed')}</p>}
        </div>
      )}
    </div>
  );
}

export function OutfitStage({ current, next, weather, onSwap, disabled, className }: {
  current: StageLook;
  next?: StageLook;
  weather?: React.ReactNode;
  onSwap?: () => void;
  disabled?: boolean;
  className?: string;
}) {
  const t = useTranslations('dashboard.today');
  const titleOf = useOutfitTitle();
  const { outfit, label } = current;
  const [image, setImage] = useState<HTMLImageElement | null>(null);
  const [inks, setInks] = useState<Record<Corner, Ink> | undefined>(PLATE);
  const [ratio, setRatio] = useState<number>();
  const measure = useCallback(() => {
    setInks(image ? measureInks(image) : PLATE);
    setRatio(image?.naturalHeight ? image.naturalWidth / image.naturalHeight : undefined);
  }, [image]);
  useEffect(() => {
    measure();
    if (!image) return;
    const observer = new ResizeObserver(measure);
    observer.observe(image);
    return () => observer.disconnect();
  }, [image, measure]);

  return (
    <section
      aria-label={t('outfit')}
      data-tl={inks?.tl}
      data-tr={inks?.tr}
      data-bl={inks?.bl}
      data-br={inks?.br}
      style={ratio ? ({ '--picture': ratio } as React.CSSProperties) : undefined}
      className={`group/stage relative overflow-hidden bg-plate ${className ?? ''}`}
    >
      {next && (
        <div key={`next:${next.outfit.id}`} data-stage="next" aria-hidden="true" className="invisible absolute inset-0">
          <Picture outfit={next.outfit} front={false} />
        </div>
      )}
      <div key={`current:${outfit.id}`} data-stage="current" className="absolute inset-0">
        <Picture outfit={outfit} front onImage={setImage} />
        {weather}
        <div className="pointer-events-none absolute inset-x-0 bottom-0 flex items-end justify-between gap-3 p-3">
          <div className={`pointer-events-auto w-[7.5rem] shrink-0 ${PHOTO_TEXT.bl}`}>
            <p className="text-label uppercase">{label}</p>
            <h1 className="line-clamp-3 break-words text-[17px] uppercase leading-[22px]">
              <Link href={`/dashboard/outfits/${outfit.id}`} className="inline-block min-h-11">{titleOf(outfit)}</Link>
            </h1>
          </div>
          <div className={`pointer-events-auto flex shrink-0 flex-col items-end text-label uppercase ${PHOTO_TEXT.br}`}>
            <a href="#pieces" className="flex min-h-11 min-w-11 items-end justify-end">{t('pieceCount', { count: outfit.items.length })}</a>
            {onSwap && (
              <button type="button" className="flex min-h-11 items-start text-label uppercase underline underline-offset-4" disabled={disabled} onClick={onSwap}>
                {t('swapOne')}
              </button>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
