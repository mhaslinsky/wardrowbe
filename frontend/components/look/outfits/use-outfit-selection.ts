'use client';

import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import type { BulkSelection } from '@/components/bulk-action-toolbar';
import { fetchOutfitRecordPage, useBulkDeleteOutfits, type OutfitRecordFilters } from '@/lib/hooks/use-outfits';
import { MAX_PAGE_SIZE } from '@/lib/pagination';
import { chunkArray } from '@/lib/utils';
import { wasRefused } from '@/lib/was-refused';

const nothing = (): BulkSelection => ({ mode: 'none', selectedIds: new Set(), excludedIds: new Set() });

async function matchingOutfitIds(filters: OutfitRecordFilters, total: number, excludedIds: ReadonlySet<string>) {
  const ids = new Set<string>();
  for (let page = 1; page <= Math.ceil(total / MAX_PAGE_SIZE); page++) {
    const result = await fetchOutfitRecordPage(filters, page, MAX_PAGE_SIZE);
    if (result.total !== total) throw new Error('Outfit selection changed');
    for (const outfit of result.outfits) ids.add(outfit.id);
  }
  if (ids.size !== total) throw new Error('Outfit selection changed');
  return Array.from(ids).filter((id) => !excludedIds.has(id));
}

/** Which outfits are picked, and deleting them. */
export function useOutfitSelection({ filters, view, outfits, total }: {
  filters: OutfitRecordFilters;
  view: string;
  outfits: { id: string }[];
  total: number;
}) {
  const t = useTranslations('outfits');
  const bulkDelete = useBulkDeleteOutfits();
  const [selecting, setSelecting] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [selection, setSelection] = useState<BulkSelection>(nothing);
  const clear = () => setSelection(nothing());
  const stop = () => {
    setSelecting(false);
    clear();
  };

  // A changed list drops the picks; another loaded page does not. The search words reach the
  // list after they reach the address, so both count.
  const asked = JSON.stringify(filters);
  useEffect(stop, [view, asked]); // eslint-disable-line react-hooks/exhaustive-deps

  const isSelected = (id: string) =>
    selection.mode === 'all' ? !selection.excludedIds.has(id) : selection.selectedIds.has(id);

  const select = (id: string, checked: boolean) => {
    setSelection((before) => {
      if (before.mode === 'all') {
        const excludedIds = new Set(before.excludedIds);
        if (checked) excludedIds.delete(id);
        else excludedIds.add(id);
        return { ...before, excludedIds };
      }
      const selectedIds = new Set(before.selectedIds);
      if (checked) selectedIds.add(id);
      else selectedIds.delete(id);
      return { mode: selectedIds.size > 0 ? 'some' : 'none', selectedIds, excludedIds: new Set() };
    });
  };

  const selectLoaded = () => {
    setSelection((before) => {
      const allPicked =
        (before.mode === 'all' && before.excludedIds.size === 0) ||
        (before.mode === 'some' && before.selectedIds.size === outfits.length && outfits.length > 0);
      if (allPicked) return nothing();
      return { mode: 'some', selectedIds: new Set(outfits.map((outfit) => outfit.id)), excludedIds: new Set() };
    });
  };

  const remove = async () => {
    if (deleting) return;
    setDeleting(true);
    let deleted = 0;
    let failed = 0;
    let refused = 0;
    // A failure before the first delete is sent leaves nothing in doubt.
    let sent = false;
    let stopped = false;
    try {
      // The bulk route's own filters can match outfits outside the record list.
      const ids = selection.mode === 'all'
        ? await matchingOutfitIds(filters, total, selection.excludedIds)
        : Array.from(selection.selectedIds);
      for (const outfitIds of chunkArray(ids, MAX_PAGE_SIZE)) {
        sent = true;
        const result = await bulkDelete.mutateAsync({ outfit_ids: outfitIds });
        deleted += result.deleted;
        const chunkRefused = result.refused_ids?.length ?? 0;
        refused += chunkRefused;
        failed += result.failed - chunkRefused;
      }
      clear();
    } catch (error) {
      stopped = true;
      if (deleted > 0) clear();
      if (sent && !wasRefused(error)) toast.info(t('bulkActions.deleteUnknown', { count: deleted }));
      else if (deleted > 0) toast.info(t('bulkActions.deletedSome', { count: deleted }));
      else toast.error(t('bulkActions.deleteError'));
    } finally {
      setDeleting(false);
    }
    // A stopped delete has said its count already.
    if (deleted > 0 && !stopped) toast.success(t('bulkActions.deleteSuccess', { count: deleted }));
    if (failed > 0) toast.error(t('bulkActions.deletePartialFailed', { count: failed }));
    if (refused > 0) toast.error(t('bulkActions.deleteRefused'));
  };

  return {
    selecting,
    deleting,
    selection,
    start: () => setSelecting(true),
    stop,
    clear,
    isSelected,
    select,
    selectLoaded,
    selectMatching: () => setSelection({ mode: 'all', selectedIds: new Set(), excludedIds: new Set() }),
    remove,
  };
}
