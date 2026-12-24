'use client';

import { useState, type CSSProperties, type ReactNode } from 'react';

import { PhotoButton } from '@/components/photo-button';

/** The photo with the pieces beside it. */
export function OutfitPicture({ src, full, alt, children }: {
  src: string;
  full: string;
  alt: string;
  children: ReactNode;
}) {
  // On a computer the frame takes the picture's proportions, so nothing is empty around it.
  const [ratio, setRatio] = useState(0.75);
  return (
    <div
      data-layout="picture-beside"
      style={{ '--ratio': ratio } as CSSProperties}
      className="grid h-[min(530px,62svh)] min-h-80 grid-cols-[minmax(0,262fr)_minmax(0,150fr)] lg:flex lg:h-auto lg:min-h-64 lg:[--tall:min(820px,calc(100svh-12rem))]"
    >
      <PhotoButton src={full} alt={alt} className="relative min-h-0 min-w-0 bg-muted lg:aspect-[var(--ratio)] lg:w-[min(36vw,calc(var(--tall)*var(--ratio)))] lg:flex-none">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={src}
          alt={alt}
          className="absolute inset-0 h-full w-full object-contain"
          onLoad={(event) => {
            const { naturalWidth, naturalHeight } = event.currentTarget;
            if (naturalWidth && naturalHeight) setRatio(naturalWidth / naturalHeight);
          }}
        />
      </PhotoButton>
      <div className="relative min-h-0 min-w-0 lg:w-40 lg:flex-none xl:w-52">{children}</div>
    </div>
  );
}
