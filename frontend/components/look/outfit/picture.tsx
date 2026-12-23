'use client';

import type { ReactNode } from 'react';

/** The photo with the pieces beside it. */
export function OutfitPicture({ src, href, alt, children }: {
  src: string;
  href: string;
  alt: string;
  children: ReactNode;
}) {
  return (
    <div data-layout="picture-beside" className="grid h-[min(530px,62svh)] min-h-80 grid-cols-[minmax(0,262fr)_minmax(0,150fr)] lg:h-[calc(100svh-14rem)] lg:max-h-[820px]">
      <a href={href} target="_blank" rel="noopener noreferrer" className="relative min-h-0 min-w-0 bg-muted">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={src} alt={alt} className="absolute inset-0 h-full w-full object-contain" />
      </a>
      <div className="relative min-h-0 min-w-0">{children}</div>
    </div>
  );
}
