'use client';

import { useEffect, useRef, useState } from 'react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import type { BulkDeleteResult } from '@/components/bulk-delete-result-dialog';
import type { BulkSelection } from '@/components/bulk-action-toolbar';
import { ApiError } from '@/lib/api';
import {
  BulkOperationParams,
  deletedBefore,
  useArchiveItems,
  useBulkDeleteItems,
  useBulkReanalyzeItems,
  useBulkRedrawPhotos,
  useBulkRemoveBackgroundItems,
  useBulkRotateItems,
} from '@/lib/hooks/use-items';
import type { Item } from '@/lib/types';
import type { ClosetView } from './use-closet-view';

function changedCount(error: unknown): number | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  const detail = (error.data as { detail?: { error_code?: string; count?: number } } | undefined)?.detail;
  return detail?.error_code === 'SELECTION_CHANGED' ? detail.count ?? null : null;
}

const NOTHING = (): BulkSelection => ({ mode: 'none', selectedIds: new Set(), excludedIds: new Set() });

/** Picking several pieces, and everything that can be done to them at once. */
export function useClosetSelection(view: ClosetView, items: Item[], total: number) {
  const t = useTranslations('wardrobe');
  const [selecting, setSelecting] = useState(false);
  const [selection, setSelection] = useState<BulkSelection>(NOTHING);
  // Set when the server found another number than the one confirmed: the same delete, asked again.
  const [recount, setRecount] = useState<{ request: BulkOperationParams; startedIn: string; count: number } | null>(null);
  const [deleteResult, setDeleteResult] = useState<BulkDeleteResult | null>(null);
  const bulkDelete = useBulkDeleteItems();
  const archiveItems = useArchiveItems();
  const bulkReanalyze = useBulkReanalyzeItems();
  const bulkRotate = useBulkRotateItems();
  const bulkRemoveBackground = useBulkRemoveBackgroundItems();
  const bulkRedraw = useBulkRedrawPhotos();

  const clear = () => setSelection(NOTHING());

  // A selection belongs to the view it was made in; while a delete runs it stays as it is.
  const belongsTo = useRef(view.key);
  useEffect(() => {
    if (bulkDelete.isPending || belongsTo.current === view.key) return;
    belongsTo.current = view.key;
    clear();
  }, [view.key, bulkDelete.isPending]);

  const shownView = useRef(view.key);
  shownView.current = view.key;

  // A hidden item left selected would be deleted with the next bulk delete.
  const drop = (ids: string[]) => {
    setSelection((prev) => {
      const selectedIds = new Set(prev.selectedIds);
      const excludedIds = new Set(prev.excludedIds);
      ids.forEach((id) => {
        selectedIds.delete(id);
        excludedIds.delete(id);
      });
      const mode = prev.mode === 'some' && selectedIds.size === 0 ? 'none' : prev.mode;
      return { mode, selectedIds, excludedIds };
    });
  };

  const isSelected = (id: string) =>
    selection.mode === 'all' ? !selection.excludedIds.has(id) : selection.selectedIds.has(id);

  // What is picked stays as it is while a delete runs.
  const select = (id: string, checked: boolean) => {
    if (bulkDelete.isPending) return;
    setSelection((prev) => {
      if (prev.mode === 'all') {
        const next = new Set(prev.excludedIds);
        if (checked) next.delete(id);
        else next.add(id);
        return { ...prev, excludedIds: next };
      }
      const next = new Set(prev.selectedIds);
      if (checked) next.add(id);
      else next.delete(id);
      return { mode: next.size > 0 ? 'some' : 'none', selectedIds: next, excludedIds: new Set() };
    });
  };

  const selectLoaded = () => {
    if (bulkDelete.isPending) return;
    setSelection((prev) => {
      const full =
        (prev.mode === 'all' && prev.excludedIds.size === 0) ||
        (prev.mode === 'some' && prev.selectedIds.size === items.length && items.length > 0);
      if (full) return NOTHING();
      return { mode: 'some', selectedIds: new Set(items.map((item) => item.id)), excludedIds: new Set() };
    });
  };

  const params = (): BulkOperationParams =>
    selection.mode === 'all'
      ? { select_all: true, excluded_ids: Array.from(selection.excludedIds), filters: view.selectionFilters }
      : { item_ids: Array.from(selection.selectedIds) };

  const redraw = async (retry: boolean) => {
    try {
      const results = await bulkRedraw.mutateAsync({ ...params(), retry });
      const failed = results.filter((result) => result.error).length;
      const generated = results.filter((result) => result.status === 'generated').length;
      toast.success(t('photoRedraw.bulkResult', { generated, failed }));
      if (failed) toast.info(t('photoRedraw.bulkFailed'));
    } catch {
      toast.error(t('photoRedraw.bulkError'));
    }
  };

  // Fixed at the moment of confirming, so nothing pressed later changes what is deleted.
  const confirmed = (): BulkOperationParams => {
    // The server leaves alone whatever has left this view since it was picked.
    const request: BulkOperationParams = { ...params(), filters: view.selectionFilters };
    // Pieces picked by hand are named; "all matching" is only a number until the server looks.
    if (selection.mode === 'all') request.expected_count = Math.max(0, total - selection.excludedIds.size);
    return request;
  };

  const send = async (request: BulkOperationParams, startedIn: string) => {
    try {
      const result = await bulkDelete.mutateAsync(request);
      const skipped = result.skipped_ids?.length ?? 0;
      const archiveOnly = result.archive_only ?? [];
      const failed = result.failed_ids?.length ?? 0;
      if (archiveOnly.length > 0) {
        setDeleteResult({
          deleted: result.deleted,
          failed,
          archiveIds: archiveOnly.map((entry) => entry.id),
          alreadyArchived: request.filters?.is_archived === true,
          skipped,
          view: startedIn,
        });
      } else {
        if (skipped > 0) toast.info(t('archive.skipped', { count: skipped }));
        if (result.deleted > 0 || skipped === 0) {
          toast.success(t('bulkActions.deleteSuccess', { count: result.deleted }));
        }
        if (failed > 0) toast.error(t('bulkActions.deletePartialFailed', { count: failed }));
      }
      // A selection made in another view since is not this delete's to clear.
      if (shownView.current === startedIn) clear();
    } catch (error) {
      // Earlier batches of a large delete stay deleted when a later one is refused.
      const done = deletedBefore(error);
      // Only a refusal says the batch on its way did not go through. A lost connection, a proxy's
      // 5xx or an answer that cannot be read leaves that unknown.
      const refused = error instanceof ApiError && error.status >= 400 && error.status < 500;
      if (!refused) {
        toast.info(t('closet.deleteUnknown', { count: done }));
        return;
      }
      if (done > 0) toast.info(t('closet.deletedSome', { count: done }));
      const now = changedCount(error);
      if (now === null) {
        if (done === 0) toast.error(t('bulkActions.deleteError'));
      } else if (now > 0 && shownView.current === startedIn) setRecount({ request, startedIn, count: now });
      else {
        if (done === 0) toast.info(t('closet.nothingDeleted'));
        if (now === 0) clear();
      }
    }
  };

  const archiveAll = async (ids: string[], startedIn: string) => {
    const { archivedIds, failedIds } = await archiveItems.mutateAsync(ids);
    drop(archivedIds);
    if (archivedIds.length > 0) toast.success(t('archive.doneMany', { count: archivedIds.length }));
    if (failedIds.length === 0) return;
    toast.error(t('archive.errorMany', { count: failedIds.length }));
    // Selected again for a second try, unless these items are no longer on screen.
    if (shownView.current !== startedIn) return;
    setSelecting(true);
    setSelection((prev) =>
      prev.mode === 'all'
        ? prev
        : { mode: 'some', selectedIds: new Set([...Array.from(prev.selectedIds), ...failedIds]), excludedIds: new Set() },
    );
  };

  const reanalyze = async () => {
    try {
      const result = await bulkReanalyze.mutateAsync(params());
      if (result.queued > 20) toast.success(t('bulkActions.reanalyzeMany', { count: result.queued }));
      else if (result.queued > 0) toast.success(t('bulkActions.reanalyzeQueued', { count: result.queued }));
      // A batch that is all in progress must not read as a bare "0 items queued" success.
      if (result.skipped > 0) toast.info(t('bulkActions.reanalyzeSkipped', { count: result.skipped }));
      if (result.cooldown > 0) toast.info(t('bulkActions.reanalyzeCooldown', { count: result.cooldown }));
      if (result.failed > 0) toast.error(t('bulkActions.reanalyzePartialFailed', { count: result.failed }));
      clear();
    } catch {
      toast.error(t('bulkActions.reanalyzeError'));
    }
  };

  const rotate = async (direction: 'cw' | 'ccw') => {
    try {
      const result = await bulkRotate.mutateAsync({ ...params(), direction });
      if (result.queued > 0) toast.success(t('bulkActions.rotateQueued', { count: result.queued }));
      if (result.skipped > 0) toast.info(t('bulkActions.rotateSkipped', { count: result.skipped }));
      if (result.failed > 0) toast.error(t('bulkActions.rotatePartialFailed', { count: result.failed }));
      clear();
    } catch {
      toast.error(t('bulkActions.rotateError'));
    }
  };

  const removeBackground = async () => {
    try {
      const result = await bulkRemoveBackground.mutateAsync(params());
      if (result.queued > 0) toast.success(t('bulkActions.removeBackgroundQueued', { count: result.queued }));
      if (result.skipped > 0) toast.info(t('bulkActions.removeBackgroundSkipped', { count: result.skipped }));
      if (result.already_done > 0) {
        toast.info(t('bulkActions.removeBackgroundAlreadyDone', { count: result.already_done }));
      }
      if (result.failed > 0) {
        toast.error(t('bulkActions.removeBackgroundPartialFailed', { count: result.failed }));
      }
      clear();
    } catch {
      toast.error(t('bulkActions.removeBackgroundError'));
    }
  };

  return {
    selecting: selecting || selection.mode !== 'none',
    start: () => setSelecting(true),
    stop: () => {
      if (bulkDelete.isPending) return;
      setSelecting(false);
      clear();
    },
    selection,
    isSelected,
    select,
    selectLoaded,
    selectMatching: () => {
      if (!bulkDelete.isPending) setSelection({ mode: 'all', selectedIds: new Set(), excludedIds: new Set() });
    },
    clear,
    drop,
    params,
    redraw,
    remove: () => send(confirmed(), shownView.current),
    recount: recount?.count ?? null,
    dropRecount: () => setRecount(null),
    removeRecounted: () => {
      if (recount) void send({ ...recount.request, expected_count: recount.count }, recount.startedIn);
      setRecount(null);
    },
    archiveAll,
    reanalyze,
    rotate,
    removeBackground,
    deleteResult,
    closeDeleteResult: () => setDeleteResult(null),
    isArchiving: archiveItems.isPending,
    isDeleting: bulkDelete.isPending,
    isReanalyzing: bulkReanalyze.isPending,
    isRotating: bulkRotate.isPending,
    isRemovingBackground: bulkRemoveBackground.isPending,
    isRedrawing: bulkRedraw.isPending,
  };
}
