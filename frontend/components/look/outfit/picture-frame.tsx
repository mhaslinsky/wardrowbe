'use client';

import { useState, type CSSProperties, type SyntheticEvent } from 'react';
import Image from 'next/image';
import { useTranslations } from 'next-intl';

import { PhotoButton } from '@/components/photo-button';
import { cn } from '@/lib/utils';

/** The one shape of a drawn outfit picture, width over height, and the same as a class. */
export const PICTURE_RATIO = 2 / 3;
export const PICTURE_ASPECT = 'aspect-[2/3]';
const PHOTO_RATIO = 3 / 4;

/** Tells what stands in a picture's place while it is drawn. The parent is positioned. */
export function DrawingState() {
  const t = useTranslations('outfits.preview');
  return (
    <div className="pointer-events-none absolute inset-0 flex items-center justify-center overflow-hidden p-2">
      <div aria-hidden="true" className="absolute inset-y-0 left-0 w-1/2 animate-sweep bg-gradient-to-r from-transparent via-photo-ink/20 to-transparent motion-reduce:hidden dark:via-photo-paper/20" />
      {/* It fades in late, so that finding a picture that exists does not flash it. */}
      <div role="status" className="relative max-w-full bg-foreground px-4 py-3 text-center text-background shadow-lg animate-in fade-in fill-mode-both delay-300">
        <p className="text-text font-semibold leading-5">{t('drawing')}</p>
        <p className="mt-1 text-label tracking-normal">{t('drawingTime')}</p>
        <div aria-hidden="true" className="mt-3 h-1 overflow-hidden bg-background/30 motion-reduce:hidden">
          <div className="h-full w-1/2 animate-sweep bg-background" />
        </div>
      </div>
    </div>
  );
}

/** A drawn picture loses only its sides, so one narrower than the frame keeps its own shape. */
export function usePictureRatio(drawn: boolean) {
  const [natural, setNatural] = useState<number>();
  return {
    ratio: drawn ? Math.min(natural ?? PICTURE_RATIO, PICTURE_RATIO) : natural ?? PHOTO_RATIO,
    onLoad: (event: SyntheticEvent<HTMLImageElement>) => {
      const { naturalWidth, naturalHeight } = event.currentTarget;
      if (naturalWidth && naturalHeight) setNatural(naturalWidth / naturalHeight);
    },
  };
}

/** The same shape, centered in a box whose size is set by `className`. */
export function BoxedPicture({ src, alt, drawn, className }: { src: string; alt: string; drawn: boolean; className?: string }) {
  const { ratio, onLoad } = usePictureRatio(drawn);
  return (
    <span className={cn('flex justify-center overflow-hidden', className)}>
      <span className="relative block h-full max-w-full overflow-hidden" style={{ aspectRatio: ratio }}>
        <Image unoptimized src={src} alt={alt} fill onLoad={onLoad} className={drawn ? 'object-cover' : 'object-contain'} />
      </span>
    </span>
  );
}

/** A box no larger than its picture, at most `--tall` high. Without a picture it is the empty frame. */
export function FramedPicture({ src, full, alt, drawn, drawing, className }: {
  src?: string | null;
  /** The whole picture, opened by a tap. */
  full?: string;
  alt: string;
  /** Drawn by the AI, not the person's own photo. */
  drawn: boolean;
  drawing?: boolean;
  className?: string;
}) {
  const { ratio, onLoad } = usePictureRatio(drawn);
  const image = src && (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={src} alt={alt} onLoad={onLoad} className={cn('absolute inset-0 h-full w-full', drawn ? 'object-cover' : 'object-contain')} />
  );
  return (
    <div
      style={{ '--ratio': src ? ratio : PICTURE_RATIO } as CSSProperties}
      className={cn('relative aspect-[var(--ratio)] w-[min(100%,calc(var(--tall)*var(--ratio)))] overflow-hidden', !src && 'bg-plate', className)}
    >
      {image && full ? <PhotoButton src={full} alt={alt} className="absolute inset-0 h-full w-full">{image}</PhotoButton> : image}
      {drawing && <DrawingState />}
    </div>
  );
}
