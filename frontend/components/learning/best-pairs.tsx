'use client';

import Image from 'next/image';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { TILE_GAP } from '@/components/look/list-grid';
import { clothesClass, CUT_OUT, PiecePlate } from '@/components/look/tile';
import { SettingsPart } from '@/components/settings/rows';
import type { ItemInfo, ItemPair } from '@/lib/hooks/use-learning';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { cn } from '@/lib/utils';

function PairPiece({ item }: { item: ItemInfo }) {
  const typeLabel = useTypeLabel();
  return (
    <Link href={`/dashboard/wardrobe?item=${item.id}`} aria-label={item.name || typeLabel(item.type)} className="min-w-0 flex-1">
      <PiecePlate
        className="aspect-[4/5]"
        fallback={<span className="break-words p-1 text-center text-sm">{typeLabel(item.type)}</span>}
        picture={item.thumbnail_url && (
          <Image src={item.thumbnail_url} alt="" fill className={cn(clothesClass(item.thumbnail_url), CUT_OUT, 'p-2 lg:p-2')} sizes="(min-width: 1024px) 10vw, 25vw" />
        )}
      />
    </Link>
  );
}

/** Two pieces side by side on one plate, each leading to its page. */
export function BestPairs({ pairs }: { pairs: ItemPair[] }) {
  const t = useTranslations('learning');
  return (
    <SettingsPart title={t('bestCombinations.title')}>
      <ul className={cn('-mx-4 grid grid-cols-2 sm:-mx-6 sm:grid-cols-3 lg:mx-0 lg:grid-cols-5', TILE_GAP)}>
        {pairs.map((pair, index) => (
          <li key={index} className="min-w-0 pb-4">
            <div className="flex">
              <PairPiece item={pair.item1} />
              <PairPiece item={pair.item2} />
            </div>
            <p className="flex flex-wrap justify-between gap-x-2 px-4 pt-2 text-sm lg:px-3">
              <span>{t('successRate', { percent: pair.times_paired > 0 ? Math.round((pair.times_accepted / pair.times_paired) * 100) : 0 })}</span>
              <span className="text-muted-foreground">{t('timesPaired', { count: pair.times_paired })}</span>
            </p>
          </li>
        ))}
      </ul>
    </SettingsPart>
  );
}
