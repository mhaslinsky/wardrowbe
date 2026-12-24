'use client';

import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';
import { useItemPages } from '@/lib/hooks/use-items';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { slotsForType } from '@/lib/studio/canonical-order';
import type { Item } from '@/lib/types';

function canSwap(originalType: string, item: Item, selectedIds: string[]) {
  const slots = slotsForType(originalType);
  const candidateSlots = slotsForType(item.type);
  const sameSlot = slots.length > 0
    ? slots.length === candidateSlots.length && slots.every((slot) => candidateSlots.includes(slot))
    : originalType === item.type;
  return sameSlot && item.status === 'ready' && !item.is_archived && !item.needs_wash && !selectedIds.includes(item.id);
}

export function SwapPicker({ outfit, onConfirm }: { outfit: Outfit; onConfirm: (ids: string[]) => void }) {
  const t = useTranslations('outfits.day');
  const common = useTranslations('common');
  const typeLabel = useTypeLabel();
  const [ids, setIds] = useState(outfit.items.map((item) => item.id));
  const [pageCount, setPageCount] = useState(1);
  const wardrobe = useItemPages({ needs_wash: false, is_archived: false }, pageCount, 100);
  const hasMore = wardrobe.hasMore && !wardrobe.lastPageEmpty;
  const loading = wardrobe.isLoading || wardrobe.isFetching || hasMore;
  // Cached pages can leave fetch flags unchanged, so progress follows page counts.
  useEffect(() => {
    if (hasMore && wardrobe.loadedPages === pageCount && !wardrobe.isLoading && !wardrobe.isFetching && !wardrobe.isError) {
      setPageCount((count) => count === wardrobe.loadedPages ? count + 1 : count);
    }
  }, [hasMore, pageCount, wardrobe.loadedPages, wardrobe.isLoading, wardrobe.isFetching, wardrobe.isError]);
  return <div className="space-y-3">
    {outfit.items.map((piece, index) => <label key={piece.id} className="block space-y-1">
      <span>{piece.name || typeLabel(piece.type)}</span>
      <select className="block min-h-11 w-full rounded border bg-background p-2" value={ids[index]} onChange={(event) => {
        const nextIds = [...ids];
        nextIds[index] = event.target.value;
        setIds(nextIds);
      }}>
        <option value={piece.id}>{piece.name || typeLabel(piece.type)}</option>
        {wardrobe.items.filter((item) => canSwap(piece.type, item, ids.filter((_, position) => position !== index)))
          .filter((item) => item.id !== piece.id)
          .sort((first, second) => (first.name || typeLabel(first.type)).localeCompare(second.name || typeLabel(second.type)))
          .map((item) => <option key={item.id} value={item.id}>{item.name || typeLabel(item.type)}</option>)}
      </select>
    </label>)}
    {wardrobe.isError ? <p role="alert">{common('unexpectedError')}</p> : loading && <p role="status">{common('loading')}</p>}
    <Button className="min-h-11" disabled={loading || wardrobe.isError || ids.every((id, index) => id === outfit.items[index].id)} onClick={() => onConfirm(ids)}>{t('wore')}</Button>
  </div>;
}
