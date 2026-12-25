'use client';

import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useCallback, useEffect, useRef, useState } from 'react';
import { DrawingState, PICTURE_RATIO } from '@/components/look/outfit/picture-frame';
import { clothesClass } from '@/components/look/tile';
import { measureWords, PHOTO_TEXT, SHADE_AT_WORDS_END, SHADE_WORDS_END, type Edge, type Measured, type Measurement } from '@/components/look/photo-tone';
import { useFlick, type Side } from '@/components/look/use-flick';
import { useOutfitPreview } from '@/lib/hooks/use-outfit-preview';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { PREVIEW_PHOTO_ADDRESS } from '@/lib/places';
import { cn } from '@/lib/utils';

export interface StageLook {
  /** The suggestion an answer is for; absent once the outfit is worn. */
  id?: string;
  outfit: Outfit;
  /** Which one this is, shown above the name. */
  label: string;
}

const TEXT_BUTTON = 'flex min-h-11 items-center text-label uppercase underline underline-offset-4';
// Without a picture the words stand on the plate, which follows the mode.
const PLATE: Measured = { tl: 'plate', tr: 'plate', bl: 'plate', br: 'plate', top: 0, bottom: 0, topHeight: 0, bottomHeight: 0 };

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
  const { preview: saved, drawing, drawingFailed, pending, error, missingPhoto, draw } = useOutfitPreview(outfit.id);
  // The card's chosen picture, then the person's photo from another day, before a drawn one.
  const source = outfit.card_image_url || outfit.other_day_photo_url || (saved ? saved.medium_url || saved.image_url : null);
  // A drawing never replaces the person's own photo.
  const own = outfit.card_image_url ? outfit.card_image_choice !== 'preview' : !!outfit.other_day_photo_url;
  const [loaded, setLoaded] = useState<HTMLImageElement | null>(null);
  useEffect(() => { onImage?.(loaded && loaded.getAttribute('src') === source ? loaded : null); }, [source, loaded, onImage]);

  if (source) {
    return (
      <>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img key={source} src={source} alt={t('pictureOf', { name: title })} draggable={false} onLoad={(event) => setLoaded(event.currentTarget)} className="h-full w-full bg-plate object-contain" />
      {drawing && !own && <DrawingState />}
      {front && drawingFailed && !own && (
        <div role="alert" className="absolute inset-x-0 top-1/2 flex -translate-y-1/2 justify-center p-2">
          <Link href={`/dashboard/outfits/${outfit.id}`} className="flex min-h-11 items-center bg-foreground px-4 text-text font-semibold text-background underline underline-offset-4 shadow-lg">{preview('failed')}</Link>
        </div>
      )}
      </>
    );
  }
  return (
    <div className="relative flex h-full w-full flex-col items-center gap-1 bg-plate px-3 pb-28 pt-24 text-plate-foreground">
      <ul className={cn('grid min-h-0 w-full flex-1 auto-rows-fr gap-2', outfit.items.length > 4 ? 'grid-cols-3' : 'grid-cols-2', drawing && 'opacity-40')}>
        {outfit.items.map((item) => {
          const piece = item.medium_url || item.image_url || item.thumbnail_url;
          return (
            <li key={item.id} className="grid min-h-0 min-w-0 grid-rows-1 place-items-center">
              {piece ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={piece} draggable={false} alt={item.name || typeLabel(item.type)} className={cn(clothesClass(piece), 'h-full w-full object-contain')} />
              ) : (
                <span className="text-center text-label">{item.name || typeLabel(item.type)}</span>
              )}
            </li>
          );
        })}
      </ul>
      {front && (
        <div className="flex flex-col items-center text-center">
          <button type="button" className={cn(TEXT_BUTTON, drawing && 'invisible')} disabled={pending} onClick={() => draw()}>
            {preview('see')}
          </button>
          {missingPhoto && <Link className={TEXT_BUTTON} href={PREVIEW_PHOTO_ADDRESS}>{preview('addPhoto')}</Link>}
          {error && <p role="alert" className="text-text">{preview('failed')}</p>}
        </div>
      )}
      {drawing && <DrawingState />}
    </div>
  );
}

// Only a picture that was let go moves by itself, and not for those who asked for less motion.
const SETTLES = 'motion-safe:transition-[transform,opacity] motion-safe:duration-200 motion-safe:ease-out';
const AWAY: Record<Side, string> = { no: 'translateX(-140%) rotate(-16deg)', yes: 'translateY(-40%) scale(0.1)' };

function cardProps(away: Side | undefined, moved: number | null) {
  return {
    className: cn(
      'absolute inset-0 origin-[50%_90%]',
      moved === null ? SETTLES : 'shadow-2xl',
      away && 'pointer-events-none motion-reduce:opacity-0',
      away === 'yes' && 'opacity-0',
    ),
    style: { transform: away ? AWAY[away] : moved === null ? undefined : `translateX(${moved}px) rotate(${moved / 25}deg)` },
  };
}

/** The word of where the picture is heading. */
function Heading({ lean }: { lean: Side | null }) {
  const day = useTranslations('outfits.day');
  const t = useTranslations('dashboard.today');
  const word = 'absolute top-[45%] max-w-[60%] font-title text-display uppercase text-foreground';
  return (
    <div aria-hidden="true" className={cn('pointer-events-none absolute inset-0', !lean && 'hidden')}>
      <div className="absolute inset-0 bg-background/60" />
      <span data-word="no" className={cn(word, 'right-4 text-right', lean !== 'no' && 'hidden')}>{day('notToday')}</span>
      <span data-word="yes" className={cn(word, 'left-4', lean !== 'yes' && 'hidden')}>{t('wear')}</span>
    </div>
  );
}

export function OutfitStage({ current, next, weather, undo, onSwap, disabled, className, onFlick, onLean, away, queued }: {
  /** A flick, or an arrow key while the picture has focus. */
  onFlick?: (side: Side, id: string) => void;
  onLean?: (side: Side | null) => void;
  /** The side the current picture has left by, while its answer is saved. */
  away?: Side;
  /** The same for the next one, flicked before that save ended. */
  queued?: Side;
  current: StageLook;
  next?: StageLook;
  weather?: React.ReactNode;
  /** Stands above the piece count. */
  undo?: React.ReactNode;
  onSwap?: () => void;
  disabled?: boolean;
  className?: string;
}) {
  const t = useTranslations('dashboard.today');
  const titleOf = useOutfitTitle();
  const { outfit, label } = current;
  // Once the current picture has left, the next one is in front and can be flicked.
  const nextInFront = away === 'no' && !!next && !queued;
  const front = away ? next : current;
  const { moved, lean, handlers } = useFlick({ target: front?.id, enabled: !!onFlick && (away ? nextInFront : !disabled), onFlick, onLean });
  const [image, setImage] = useState<HTMLImageElement | null>(null);
  const [tone, setTone] = useState<Measured | undefined>(PLATE);
  // The likely shape until the picture has loaded, so that the page moves little.
  const photo = !!(outfit.card_image_url || outfit.other_day_photo_url);
  const [ratio, setRatio] = useState<number | undefined>(photo ? PICTURE_RATIO : undefined);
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
    setRatio(image?.naturalHeight ? image.naturalWidth / image.naturalHeight : photo ? PICTURE_RATIO : undefined);
  }, [image, photo]);
  useEffect(() => {
    measure();
    const section = stage.current;
    if (!image || !section) return;
    const resized = new ResizeObserver(measure);
    resized.observe(image);
    // The weather's words arrive on their own time, and the fonts move the lines.
    const changed = new MutationObserver(measure);
    changed.observe(section, { childList: true, subtree: true, characterData: true });
    // Dark mode changes the plate beside a picture.
    changed.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
    let live = true;
    void document.fonts?.ready.then(() => { if (live) measure(); });
    return () => {
      live = false;
      resized.disconnect();
      changed.disconnect();
    };
  }, [image, measure, outfit.id]);

  return (
    <section
      {...handlers}
      onDragStart={(event) => event.preventDefault()}
      onKeyDown={(event) => {
        if (event.target !== event.currentTarget || !onFlick || disabled || !current.id) return;
        if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
        // With a modifier the arrow is the browser's, such as Back.
        if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
        event.preventDefault();
        if (!event.repeat) onFlick(event.key === 'ArrowLeft' ? 'no' : 'yes', current.id);
      }}
      data-picture
      // Stays focusable once worn, so that the answer does not throw the focus away.
      tabIndex={onFlick ? 0 : -1}
      aria-keyshortcuts={onFlick ? 'ArrowLeft ArrowRight' : undefined}
      aria-label={t('outfit')}
      ref={stage}
      data-tl={tone?.tl}
      data-tr={tone?.tr}
      data-bl={tone?.bl}
      data-br={tone?.br}
      style={ratio ? ({ '--picture': ratio } as React.CSSProperties) : undefined}
      className={cn('group/stage relative overflow-hidden bg-plate', onFlick && 'touch-pan-y touch-pinch-zoom select-none', className)}
    >
      {next && (
        <div key={`next:${next.outfit.id}`} data-stage="next" aria-hidden="true" {...cardProps(queued, away ? moved : null)} {...(moved === null && !away && { className: 'invisible absolute inset-0' })}>
          <Picture outfit={next.outfit} front={false} />
          <Heading lean={away ? lean : null} />
        </div>
      )}
      <div key={`current:${outfit.id}`} data-stage="current" {...cardProps(away, away ? null : moved)}>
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
            {undo}
            <a href="#pieces" className="flex min-h-11 min-w-11 items-end justify-end">{t('pieceCount', { count: outfit.items.length })}</a>
            {onSwap && (
              <button type="button" className="flex min-h-11 items-start text-label uppercase underline underline-offset-4" disabled={disabled} onClick={onSwap}>
                {t('swapOne')}
              </button>
            )}
          </div>
        </div>
        <Heading lean={away ? null : lean} />
      </div>
    </section>
  );
}
