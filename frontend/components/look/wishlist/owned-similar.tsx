'use client';

import Link from 'next/link';
import { useLocale, useTranslations } from 'next-intl';
import { garmentImageUrl } from '@/lib/garment-image';
import { similarPieceId, type ConsideringEvidence } from '@/lib/hooks/use-considering-evidence';
import { useItem } from '@/lib/hooks/use-items';
import { useInfiniteOutfits } from '@/lib/hooks/use-outfits';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import { formatDate } from '@/lib/utils';

const PICTURES = 3;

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
  const outfits = useInfiniteOutfits({ item_id: id, is_pairing: false, owned_only: true }, 20);
  if (!item) return null;
  const name = item.name || unnamed;
  const image = garmentImageUrl(item, 'card');
  const pictured = (outfits.data?.pages[0]?.outfits ?? []).filter((outfit) => outfit.card_image_url).slice(0, PICTURES);

  return (
    <section aria-label={t('similar')} className="space-y-3 px-4 lg:px-0">
      <Link href={`/dashboard/wardrobe?item=${encodeURIComponent(id)}`} className="flex min-h-14 items-center justify-between gap-4">
        <h2 className="text-label font-semibold uppercase">{t('yours', { name, count: item.wear_count })}</h2>
        {image && <img src={image} alt="" className="h-11 w-40 shrink-0 bg-plate object-contain" />}
      </Link>
      {pictured.length > 0 && (
        <ul className="grid grid-cols-3 gap-2">
          {pictured.map((outfit) => {
            const date = outfit.feedback?.worn_at ?? outfit.scheduled_for;
            return (
              <li key={outfit.id}>
                <Link href={`/dashboard/outfits/${outfit.id}`} className="block">
                  <img src={outfit.card_image_url!} alt={title(outfit)} className="aspect-[5/8] w-full bg-plate object-cover" />
                  {date && <span className="block pt-2 text-label uppercase">{formatDate(date, locale, { month: 'short', day: 'numeric' })}</span>}
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
