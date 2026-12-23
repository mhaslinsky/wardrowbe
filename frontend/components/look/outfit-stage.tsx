'use client';

import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useCallback, useEffect, useRef, useState } from 'react';
import { measureWords, PHOTO_TEXT, SHADE_AT_WORDS_END, SHADE_WORDS_END, type Edge, type Measured, type Measurement } from '@/components/look/photo-tone';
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
const PLATE: Measured = { tl: 'dark', tr: 'dark', bl: 'dark', br: 'dark', top: 0, bottom: 0, topHeight: 0, bottomHeight: 0 };

/** A soft dark edge under the words, for a picture that neither ink reads on. */
function Shade({ edge, strength, height }: { edge: Edge; strength: number; height: number }) {
  const stop = (part: number, at: number) => `hsl(var(--photo-ink) / ${strength * part}) ${at * 100}%`;
  return (
    <div
      data-shade={edge}
      aria-hidden="true"
      className={`pointer-events-none absolute inset-x-0 ${edge === 'top' ? 'top-0' : 'bottom-0'}`}
      style={{ height, background: `linear-gradient(to ${edge === 'top' ? 'bottom' : 'top'}, ${stop(1, 0)}, ${stop(SHADE_AT_WORDS_END, SHADE_WORDS_END)}, ${stop(0, 1)})` }}
    />
  );
}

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
  useEffect(() => { onImage?.(loaded && loaded.getAttribute('src') === source ? loaded : null); }, [source, loaded, onImage]);

  if (source) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img key={source} src={source} alt={t('pictureOf', { name: title })} draggable={false} onLoad={(event) => setLoaded(event.currentTarget)} className="h-full w-full object-cover object-top" />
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
  const [tone, setTone] = useState<Measured | undefined>(PLATE);
  const [ratio, setRatio] = useState<number>();
  const stage = useRef<HTMLElement>(null);
  // Carries the shade's color token to the measurement.
  const ink = useRef<HTMLSpanElement>(null);
  const measured = useRef<Measurement>();
  const measure = useCallback(() => {
    const color = ink.current && getComputedStyle(ink.current).color.match(/\d+/g)?.slice(0, 3).map(Number);
    const found = !image ? PLATE : stage.current && color?.length === 3
      ? measureWords(stage.current, image, color as [number, number, number], measured)
      : undefined;
    setTone((previous) => (JSON.stringify(previous) === JSON.stringify(found) ? previous : found));
    setRatio(image?.naturalHeight ? image.naturalWidth / image.naturalHeight : undefined);
  }, [image]);
  useEffect(() => {
    measure();
    const section = stage.current;
    if (!image || !section) return;
    const resized = new ResizeObserver(measure);
    resized.observe(image);
    // The weather's words arrive on their own time, and the fonts move the lines.
    const changed = new MutationObserver(measure);
    changed.observe(section, { childList: true, subtree: true, characterData: true });
    void document.fonts?.ready.then(measure);
    return () => {
      resized.disconnect();
      changed.disconnect();
    };
  }, [image, measure, outfit.id]);

  return (
    <section
      aria-label={t('outfit')}
      ref={stage}
      data-tl={tone?.tl}
      data-tr={tone?.tr}
      data-bl={tone?.bl}
      data-br={tone?.br}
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
        <span ref={ink} className="hidden text-photo-ink" />
        {tone && tone.top > 0 && <Shade edge="top" strength={tone.top} height={tone.topHeight} />}
        {tone && tone.bottom > 0 && <Shade edge="bottom" strength={tone.bottom} height={tone.bottomHeight} />}
        {weather}
        <div className="pointer-events-none absolute inset-x-0 bottom-0 flex items-end justify-between gap-3 p-3">
          <div data-words="bl" className={`pointer-events-auto w-[7.5rem] shrink-0 ${PHOTO_TEXT.bl}`}>
            <p className="text-label uppercase">{label}</p>
            <h1 className="line-clamp-3 break-words text-[17px] uppercase leading-[22px]">
              <Link href={`/dashboard/outfits/${outfit.id}`} className="inline-block min-h-11">{titleOf(outfit)}</Link>
            </h1>
          </div>
          <div data-words="br" className={`pointer-events-auto flex shrink-0 flex-col items-end text-label uppercase ${PHOTO_TEXT.br}`}>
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
