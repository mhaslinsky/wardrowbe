'use client';

import type { ReactNode } from 'react';
import { useTranslations } from 'next-intl';

import { useLightbox } from '@/lib/lightbox-context';
import { cn } from '@/lib/utils';

/** A picture that opens full size in the app's viewer. */
export function PhotoButton({ src, alt, className, children }: {
  src: string;
  alt: string;
  className?: string;
  children: ReactNode;
}) {
  const t = useTranslations('wardrobe.photoViewer');
  const { open } = useLightbox();
  return (
    <button type="button" aria-label={t('open')} className={cn('cursor-zoom-in', className)} onClick={() => open([{ uri: src, alt }], 0)}>
      {children}
    </button>
  );
}
