'use client';

import { useEffect, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { AddItemDialog } from '@/components/add-item-dialog';
import { AnalysisQueuePanel } from '@/components/analysis-queue-panel';
import { BulkActionToolbar } from '@/components/bulk-action-toolbar';
import { BulkDeleteResultDialog } from '@/components/bulk-delete-result-dialog';
import { ExportDialog } from '@/components/export-dialog';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { ItemDetailDialog } from '@/components/item-detail-dialog';
import { useFeatures } from '@/lib/hooks/use-features';
import {
  useCancelAnalysis,
  useItem,
  useItemPages,
  usePhotoJobRefresh,
  useReanalyzeItem,
  useRemoveBackground,
  useRestoreItem,
  useTaggingProgress,
} from '@/lib/hooks/use-items';
import { ClosetControls } from './closet-controls';
import { ClosetGrid } from './closet-grid';
import { ClosetHeader } from './closet-header';
import { QueueLine } from './queue-line';
import { useClosetPlace } from './use-closet-place';
import { useClosetSelection } from './use-closet-selection';
import { useClosetView } from './use-closet-view';
import { useWide } from './use-wide';

// Divides by two, three and five, so that a full page ends on a full row.
const CLOSET_PAGE_SIZE = 30;
const DISMISSED_KEY = 'wardrobe-dismissed-errors';

function useDismissedErrors() {
  const [dismissed, setDismissed] = useState<Set<string>>(() => {
    try {
      const raw = window.sessionStorage.getItem(DISMISSED_KEY);
      return raw ? new Set(JSON.parse(raw)) : new Set();
    } catch {
      return new Set();
    }
  });
  useEffect(() => {
    try {
      window.sessionStorage.setItem(DISMISSED_KEY, JSON.stringify(Array.from(dismissed)));
    } catch {
      return;
    }
  }, [dismissed]);
  return [dismissed, setDismissed] as const;
}

export function ClosetScreen() {
  const t = useTranslations('wardrobe');
  const tc = useTranslations('common');
  const searchParams = useSearchParams();
  const router = useRouter();
  const view = useClosetView();
  const wide = useWide();
  const [loaded, setLoaded] = useState({ view: view.key, pages: 0 });
  const stopSelecting = useRef(() => {});
  const place = useClosetPlace(view.key, loaded, searchParams.toString(), () => stopSelecting.current());
  const list = useItemPages(view.filters, place.pages, CLOSET_PAGE_SIZE, { together: true });
  useEffect(() => setLoaded({ view: view.key, pages: list.loadedPages }), [view.key, list.loadedPages]);
  const selection = useClosetSelection(view, list.items, list.total);
  stopSelecting.current = selection.stop;
  const [addOpen, setAddOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [queueOpen, setQueueOpen] = useState(false);
  const [detailId, setDetailId] = useState<string | null>(null);
  const [dismissed, setDismissed] = useDismissedErrors();
  const { data: progress } = useTaggingProgress();
  const { data: features } = useFeatures();
  const reanalyze = useReanalyzeItem();
  const cancelAnalysis = useCancelAnalysis();
  const removeBackground = useRemoveBackground();
  const restoreItem = useRestoreItem();
  usePhotoJobRefresh(list.items);

  // ?item=<id> from another page opens that piece.
  useEffect(() => {
    const wanted = searchParams.get('item');
    if (wanted && !detailId) setDetailId(wanted);
  }, [searchParams]); // eslint-disable-line react-hooks/exhaustive-deps

  // A linked piece may not be among the loaded ones, so it is also fetched by itself.
  const listed = detailId ? list.items.find((item) => item.id === detailId) ?? null : null;
  const { data: fetched } = useItem(detailId || '');
  const detail = fetched && (!listed || fetched.updated_at >= listed.updated_at) ? fetched : listed;

  const retry = (id: string) => {
    reanalyze.mutate(id, {
      onSuccess: (result) => {
        if (result.status === 'cooldown' && result.retry_after_seconds) {
          toast.info(t('ai.retryCooldown', { seconds: result.retry_after_seconds }));
        }
      },
    });
  };

  const restore = (id: string) => {
    restoreItem.mutate(id, {
      onSuccess: () => {
        selection.drop([id]);
        toast.success(t('archive.restored'));
      },
      onError: () => toast.error(t('archive.restoreError')),
    });
  };

  const { selection: picked } = selection;
  const total = list.total;
  const photoActions = !view.archived;

  return (
    <div className="flex flex-col">
      <ClosetHeader
        view={view}
        onAdd={() => setAddOpen(true)}
        onSelect={selection.start}
        onExport={() => setExportOpen(true)}
      />
      <QueueLine progress={progress} items={list.items} dismissed={dismissed} onOpenQueue={() => setQueueOpen(true)} />

      {selection.selecting && (view.search || view.filterCount > 0) && (
        <p className="text-label font-normal tracking-normal text-muted-foreground">
          {view.search && `${tc('search')}: ${view.search} `}
          {view.filterCount > 0 && t('closet.filterCount', { count: view.filterCount })}
        </p>
      )}

      {selection.selecting && (
        // Keeps the last captions clear of the toolbar.
        <>
          <div aria-hidden className="order-last h-24 shrink-0" />
          <BulkActionToolbar
            selection={picked}
            totalItems={total}
            pageItems={list.items.length}
            onSelectAll={selection.selectLoaded}
            onSelectAllMatching={selection.selectMatching}
            onClear={selection.clear}
            onDone={selection.stop}
            onDelete={selection.remove}
            onReanalyze={photoActions ? selection.reanalyze : undefined}
            onRotate={photoActions ? selection.rotate : undefined}
            onRemoveBackground={photoActions ? selection.removeBackground : undefined}
            onRedraw={photoActions && features?.photo_redraw === true ? selection.redraw : undefined}
            onExport={photoActions ? () => setExportOpen(true) : undefined}
            isRedrawing={selection.isRedrawing}
            isDeleting={selection.isDeleting}
            isReanalyzing={selection.isReanalyzing}
            isRotating={selection.isRotating}
            isRemovingBackground={selection.isRemovingBackground}
            variant="items"
          />
        </>
      )}

      <div className="flex flex-col lg:flex-row lg:items-start lg:gap-6">
      <ClosetControls
        view={view}
        wide={wide}
        total={list.isError && list.items.length === 0 ? null : list.isLoading ? undefined : total}
        hidden={selection.selecting}
        onSearch={selection.stop}
      />
      <div className="min-w-0 flex-1">
      <ClosetGrid
        view={view}
        list={list}
        onMore={place.loadMore}
        onAdd={() => setAddOpen(true)}
        selecting={selection.selecting}
        isSelected={selection.isSelected}
        isErrorDismissed={(item) => dismissed.has(`${item.id}:${item.updated_at}`)}
        actions={{
          onOpen: setDetailId,
          onSelect: selection.select,
          onRetry: retry,
          onRetryBackgroundRemoval: (id) => removeBackground.mutate({ id }),
          onCancelAnalysis: (id) => cancelAnalysis.mutate(id),
          onDismissError: (id) => {
            const item = list.items.find((one) => one.id === id);
            if (item) setDismissed((prev) => new Set(prev).add(`${item.id}:${item.updated_at}`));
          },
          onRestore: view.archived ? restore : undefined,
          isRestoring: restoreItem.isPending,
        }}
      />
      </div>
      </div>

      <AlertDialog open={selection.recount !== null} onOpenChange={(open) => !open && selection.dropRecount()}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t('bulkDelete.confirmTitle', { count: selection.recount ?? 0 })}</AlertDialogTitle>
            <AlertDialogDescription>
              {t('closet.countChanged')} {t('bulkDelete.confirmDescription')}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{tc('cancel')}</AlertDialogCancel>
            <AlertDialogAction
              onClick={selection.removeRecounted}
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
            >
              {tc('delete')}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      <BulkDeleteResultDialog
        result={selection.deleteResult}
        onClose={selection.closeDeleteResult}
        onArchiveAll={selection.archiveAll}
        isArchiving={selection.isArchiving}
      />
      <ExportDialog
        open={exportOpen}
        onOpenChange={setExportOpen}
        viewFilters={view.selectionFilters}
        totalCount={total}
        selection={picked.mode === 'none' ? null : selection.params()}
        selectedCount={
          picked.mode === 'all' ? Math.max(0, total - picked.excludedIds.size) : picked.selectedIds.size
        }
      />
      <AddItemDialog open={addOpen} onOpenChange={setAddOpen} />
      <AnalysisQueuePanel
        open={queueOpen}
        onOpenChange={setQueueOpen}
        progress={progress}
        onRetry={retry}
        retryPending={reanalyze.isPending}
      />
      <ItemDetailDialog
        onItemLeft={(id) => selection.drop([id])}
        item={detail}
        open={!!detailId}
        onOpenChange={(open) => {
          if (open) return;
          setDetailId(null);
          if (!searchParams.has('item')) return;
          const params = new URLSearchParams(window.location.search);
          params.delete('item');
          const next = params.toString();
          router.replace(next ? `/dashboard/wardrobe?${next}` : '/dashboard/wardrobe', { scroll: false });
        }}
      />
    </div>
  );
}
