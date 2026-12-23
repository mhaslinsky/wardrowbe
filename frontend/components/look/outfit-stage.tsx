'use client';

import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { ClothesBand } from '@/components/look/clothes-band';
import { Button } from '@/components/ui/button';
import { useOutfitPreview } from '@/lib/hooks/use-outfit-preview';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { Outfit } from '@/lib/hooks/use-outfits';

export interface StageLook {
  outfit: Outfit;
  /** Which one this is, shown above the name. */
  label: string;
}

/** Its own backing, so that the words read on a dark picture as well as on a light one. */
export const ON_PHOTO = 'bg-photo-paper/85 text-photo-ink';

// Only a tap draws: each drawing costs money.
function Picture({ outfit, front }: { outfit: Outfit; front: boolean }) {
  const t = useTranslations('dashboard.today');
  const preview = useTranslations('outfits.preview');
  const title = useOutfitTitle()(outfit);
  const typeLabel = useTypeLabel();
  const { preview: saved, pending, error, missingPhoto, draw } = useOutfitPreview(outfit.id);

  if (saved) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img src={saved.medium_url || saved.image_url} alt={t('pictureOf', { name: title })} draggable={false} className="h-full w-full object-cover object-top lg:object-contain" />
    );
  }
  return (
    <div className="flex h-full w-full flex-col items-center justify-center gap-4 bg-plate px-3 text-photo-ink">
      <ClothesBand className="h-2/5">
        {outfit.items.map((item) => {
          const source = item.medium_url || item.image_url || item.thumbnail_url;
          return source ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img key={item.id} src={source} alt={item.name || typeLabel(item.type)} className="h-full w-full object-contain p-1" />
          ) : (
            <span key={item.id} className="grid place-items-center text-center text-label">{item.name || typeLabel(item.type)}</span>
          );
        })}
      </ClothesBand>
      {front && (
        <div className={`flex flex-col items-center gap-2 p-1 text-center ${ON_PHOTO}`}>
          <Button variant="outline" className="min-h-11" disabled={pending} onClick={() => draw()}>
            {pending ? preview('drawing') : preview('see')}
          </Button>
          {pending && <p role="status" className="text-text">{preview('drawing')}</p>}
          {missingPhoto && <Link className="flex min-h-11 items-center text-text underline" href="/dashboard/settings#preview-photo">{preview('addPhoto')}</Link>}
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

  return (
    <section aria-label={t('outfit')} className={`relative overflow-hidden bg-plate ${className ?? ''}`}>
      {next && (
        <div key={next.outfit.id} data-stage="next" aria-hidden="true" className="invisible absolute inset-0">
          <Picture outfit={next.outfit} front={false} />
        </div>
      )}
      <div key={outfit.id} data-stage="current" className="absolute inset-0">
        <Picture outfit={outfit} front />
        {weather}
        <div className="pointer-events-none absolute inset-x-0 bottom-0 flex items-end justify-between gap-3 p-3">
          <div className={`pointer-events-auto min-w-0 max-w-[60%] p-1 ${ON_PHOTO}`}>
            <p className="text-label uppercase">{label}</p>
            <h1 className="line-clamp-3 break-words text-[17px] uppercase leading-[22px]">
              <Link href={`/dashboard/outfits/${outfit.id}`} className="inline-block min-h-11">{titleOf(outfit)}</Link>
            </h1>
          </div>
          <div className={`pointer-events-auto flex shrink-0 flex-col items-end p-1 text-label uppercase ${ON_PHOTO}`}>
            <a href="#pieces" className="flex min-h-11 min-w-11 items-center justify-end">{t('pieceCount', { count: outfit.items.length })}</a>
            {onSwap && (
              <button type="button" className="min-h-11 text-label uppercase underline underline-offset-4" disabled={disabled} onClick={onSwap}>
                {t('swapOne')}
              </button>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
