import type { ReactNode } from 'react';

import { FramedPicture } from '@/components/look/outfit/picture-frame';

/** The photo with the pieces beside it. */
export function OutfitPicture({ src, full, alt, drawn, drawing, children }: {
  src?: string;
  full?: string;
  alt: string;
  drawn: boolean;
  drawing?: boolean;
  children: ReactNode;
}) {
  return (
    <div
      data-layout="picture-beside"
      className="flex min-h-80 [--tall:min(530px,62svh)] lg:min-h-64 lg:[--tall:min(820px,calc(100svh-12rem))]"
    >
      {/* On a phone the pieces keep a third of the width. */}
      <FramedPicture
        src={src}
        full={full}
        alt={alt}
        drawn={drawn}
        drawing={drawing}
        className="w-[min(66%,calc(var(--tall)*var(--ratio)))] flex-none self-start lg:w-[min(36vw,calc(var(--tall)*var(--ratio)))]"
      />
      <div className="relative min-w-0 flex-1 lg:w-40 lg:flex-none xl:w-52">{children}</div>
    </div>
  );
}
