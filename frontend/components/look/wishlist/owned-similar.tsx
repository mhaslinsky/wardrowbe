'use client';

import { useEffect } from 'react';
import Link from 'next/link';
import { useLocale, useTranslations } from 'next-intl';
import { clothesClass } from '@/components/look/tile';
import { garmentImageUrl } from '@/lib/garment-image';
import { similarPieceId, type ConsideringEvidence } from '@/lib/hooks/use-considering-evidence';
import { useItem, useItemWearHistory } from '@/lib/hooks/use-items';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import { useWearsBefore } from '@/lib/hooks/use-wears';
import { formatDate } from '@/lib/utils';

const PICTURES = 3;
const WEARS_SEARCHED = 20;
const PAGES_SEARCHED = 2;
// Later than any wear, so the list starts at the newest.
const ANY_DAY = '9999-12-31';

// History says which wears the piece was in; only the wear list has each one's own photo.
function useDaysWorn(itemId: string) {
  const history = useItemWearHistory(itemId, WEARS_SEARCHED).data ?? [];
  const ids = new Set(history.flatMap((entry) => entry.wear_id ?? []));
  const list = useWearsBefore(ANY_DAY);
  const own = (list.data?.pages.flatMap((page) => page.wears) ?? []).filter((wear) => ids.has(wear.wear_id));
  // Wears without a photo of their own share the outfit's, which is shown once.
  const shown = new Set<string>();
  const days = own
    .flatMap((wear) => {
      const photo = wear.outfit.selfie_photo;
      const picture = photo && (photo.medium_url || photo.image_url);
      if (!picture || shown.has(picture)) return [];
      shown.add(picture);
      return [{ wear, picture }];
    })
    .slice(0, PICTURES);
  const more = days.length < PICTURES && own.length < ids.size && (list.data?.pages.length ?? 0) < PAGES_SEARCHED
    && list.hasNextPage && !list.isFetchingNextPage && !list.isError;
  const { fetchNextPage } = list;
  useEffect(() => {
    if (more) void fetchNextPage();
  }, [more, fetchNextPage]);
  return days;
}

export function OwnedSimilar({ evidence }: { evidence: ConsideringEvidence | undefined }) {
  const id = evidence && similarPieceId(evidence);
  return id ? <SimilarPiece id={id} /> : null;
}

function SimilarPiece({ id }: { id: string }) {
  const t = useTranslations('wardrobe.considering.page');
  const unnamed = useTranslations('wardrobe.considering')('unnamed');
  const locale = useLocale();
  const title = useOutfitTitle();
  const item = useItem(id).data;
  const days = useDaysWorn(id);
  if (!item) return null;
  const name = item.name || unnamed;
  const image = garmentImageUrl(item, 'card');

  return (
    <section aria-label={t('similar')} className="space-y-3 px-4 lg:px-0">
      <Link href={`/dashboard/wardrobe?item=${encodeURIComponent(id)}`} className="flex min-h-14 items-center justify-between gap-4">
        <h2 className="text-label font-semibold uppercase">{t('yours', { name, count: item.wear_count })}</h2>
        {image && (
          // The plate is the wrapper's, so that dark mode lifts only the piece.
          <span className="block h-11 w-40 shrink-0 bg-plate">
            <img src={image} alt="" className={`${clothesClass(image)} h-full w-full object-contain`} />
          </span>
        )}
      </Link>
      {days.length > 0 && (
        <ul className="grid grid-cols-3 gap-2">
          {days.map(({ wear, picture }) => (
            <li key={wear.wear_id}>
              <Link href={`/dashboard/outfits/${wear.outfit.id}`} className="block">
                <img src={picture} alt={title(wear.outfit)} className="aspect-[5/8] w-full bg-plate object-cover" />
                <span className="block pt-2 text-label uppercase">{formatDate(wear.local_date, locale, { month: 'short', day: 'numeric' })}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
