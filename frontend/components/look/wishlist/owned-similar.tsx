'use client';

import Link from 'next/link';
import { useLocale, useTranslations } from 'next-intl';
import { garmentImageUrl } from '@/lib/garment-image';
import { similarPieceId, type ConsideringEvidence } from '@/lib/hooks/use-considering-evidence';
import { useItem, useItemWearHistory } from '@/lib/hooks/use-items';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import { useWearsBetween } from '@/lib/hooks/use-wears';
import { formatDate } from '@/lib/utils';

const PICTURES = 3;
const WEARS_SEARCHED = 20;

// History says which days the piece was worn; only the wear list has each day's own photo.
function useDaysWorn(itemId: string) {
  const history = useItemWearHistory(itemId, WEARS_SEARCHED).data ?? [];
  const worn = history.filter((entry) => entry.wear_id);
  const dates = worn.map((entry) => entry.worn_at).sort();
  const wears = useWearsBetween(dates[0] ?? '', dates[dates.length - 1] ?? '', dates.length > 0).data ?? [];
  const ids = new Set(worn.map((entry) => entry.wear_id));
  return wears
    .flatMap((wear) => {
      const photo = wear.outfit.selfie_photo;
      return ids.has(wear.wear_id) && photo ? [{ wear, picture: photo.medium_url || photo.image_url }] : [];
    })
    .slice(0, PICTURES);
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
        {image && <img src={image} alt="" className="h-11 w-40 shrink-0 bg-plate object-contain" />}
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
