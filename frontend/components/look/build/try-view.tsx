'use client';

import Link from 'next/link';
import { useTranslations } from 'next-intl';

import { OutfitPieces } from '@/components/look/outfit/pieces';
import { OutfitPicture } from '@/components/look/outfit/picture';
import { StaleLines } from '@/components/outfit-preview-stale';
import { PREVIEW_PHOTO_ADDRESS } from '@/lib/places';
import { cn } from '@/lib/utils';
import type { useTryOn } from './use-try-on';

type TryOn = ReturnType<typeof useTryOn>;

export function TryLines({ tryOn, className }: { tryOn: TryOn; className?: string }) {
  const t = useTranslations('outfits.preview');
  const tb = useTranslations('outfits.build');
  const line = cn('shrink-0 px-4 text-center text-label', className);
  return (
    <>
      {tryOn.pending && <p role="status" className={line}>{t('drawing')}</p>}
      {tryOn.missingPhoto && <Link className={cn(line, 'flex min-h-11 items-center justify-center underline')} href={PREVIEW_PHOTO_ADDRESS}>{t('addPhoto')}</Link>}
      {tryOn.failed && <p role="alert" className={cn(line, 'text-destructive')}>{t('failed')}</p>}
      {tryOn.conflict && <p role="alert" className={cn(line, 'text-destructive')}>{t('redrawConflict')}</p>}
      {tryOn.piecesChanged && <p role="alert" className={cn(line, 'text-destructive')}>{tb('piecesChanged')}</p>}
    </>
  );
}

export function TryPicture({ tryOn }: { tryOn: TryOn }) {
  const t = useTranslations('outfits.photo');
  const tb = useTranslations('outfits.build');
  const { preview, answer } = tryOn;
  if (!preview || !answer) return null;
  return (
    <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pb-[calc(3.5rem+0.5rem)]">
      <div className="lg:mx-auto lg:w-fit">
        <OutfitPicture src={preview.medium_url || preview.image_url} full={preview.image_url} alt={t('preview')}>
          <OutfitPieces items={answer.outfit.items} rideAlongIds={[]} layout="column" />
        </OutfitPicture>
      </div>
      {answer.small_pieces_differ && <p role="status" className="px-4 text-center text-label">{tb('otherSmallPieces')}</p>}
      <div className="px-4 text-center"><StaleLines preview={preview} /></div>
      <TryLines tryOn={tryOn} />
    </div>
  );
}
