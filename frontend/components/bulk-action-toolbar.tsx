'use client';

import { X, Trash2, RefreshCw, Loader2, CheckSquare, Square, MinusSquare, ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight, RotateCcw, RotateCw, Eraser, Sparkles, Download } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog';
import { RedrawConfirmation } from '@/components/photo-redraw-controls';
import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';

export interface BulkSelection {
  mode: 'none' | 'some' | 'all';
  selectedIds: Set<string>;    // Used when mode is 'some'
  excludedIds: Set<string>;    // Used when mode is 'all'
}

export type BulkDeleteVariant = 'items' | 'outfits';

interface BulkActionToolbarProps {
  selection: BulkSelection;
  totalItems: number;
  pageItems: number;
  onSelectAll: () => void;
  /** Left out while "all matching" cannot be told. */
  onSelectAllMatching?: () => void;
  onClear: () => void;
  /** Leaves selecting altogether; the close button then stays when nothing is picked. */
  onDone?: () => void;
  onDelete: () => void;
  onReanalyze?: () => void;
  onRotate?: (direction: 'cw' | 'ccw') => void;
  onRemoveBackground?: () => void;
  onRedraw?: (retry: boolean) => void;
  isRedrawing?: boolean;
  onExport?: () => void;
  isDeleting?: boolean;
  isReanalyzing?: boolean;
  isRotating?: boolean;
  isRemovingBackground?: boolean;
  variant?: BulkDeleteVariant;
  pagination?: BulkToolbarPagination;
}

export interface BulkToolbarPagination {
  page: number;
  pageSize: number;
  onPageChange: (page: number) => void;
}

export function BulkActionToolbar({
  selection,
  totalItems,
  pageItems,
  onSelectAll,
  onSelectAllMatching,
  onClear,
  onDone,
  onDelete,
  onReanalyze,
  onRotate,
  onRemoveBackground,
  onRedraw,
  isRedrawing = false,
  onExport,
  isDeleting = false,
  isReanalyzing = false,
  isRotating = false,
  isRemovingBackground = false,
  variant = 'items',
  pagination,
}: BulkActionToolbarProps) {
  const [redrawConfirm, setRedrawConfirm] = useState(false);
  const [retryRedraw, setRetryRedraw] = useState(false);
  useEffect(() => { setRedrawConfirm(false); setRetryRedraw(false); }, [selection]);
  const tr = useTranslations('wardrobe.photoRedraw');
  const t = useTranslations('common');
  const tWardrobe = useTranslations('wardrobe');
  const tOutfits = useTranslations('outfits');
  // Each variant carries a whole delete sentence so that gendered and case-inflected
  // languages are never handed a bare noun to splice into English grammar.
  const tDelete = variant === 'outfits' ? tOutfits : tWardrobe;

  const selectedCount = selection.mode === 'all'
    ? totalItems - selection.excludedIds.size
    : selection.selectedIds.size;

  // Determine checkbox state
  const isAllSelected =
    (selection.mode === 'all' && selection.excludedIds.size === 0) ||
    (selection.mode === 'some' && selection.selectedIds.size === pageItems && pageItems > 0);
  const isPartiallySelected = selection.mode === 'all'
    ? selection.excludedIds.size > 0
    : selection.selectedIds.size > 0 && selection.selectedIds.size < pageItems;
  const hasSelection = selectedCount > 0;
  const isEverythingSelected = hasSelection && selectedCount === totalItems;
  const canSelectAllMatching =
    onSelectAllMatching !== undefined && selection.mode === 'some' && selection.selectedIds.size === pageItems && pageItems > 0 && pageItems < totalItems;

  const totalPages = pagination ? Math.ceil(totalItems / pagination.pageSize) : 0;

  return (
    <div className="fixed bottom-[calc(var(--dock)+1rem)] lg:bottom-[calc(var(--dock)+1.5rem)] left-1/2 -translate-x-1/2 z-50 flex w-max max-w-[calc(100vw-1rem-env(safe-area-inset-left)-env(safe-area-inset-right))] flex-wrap items-center justify-center gap-0.5 sm:gap-3 bg-background border rounded-lg shadow-lg px-2 sm:px-4 py-2 sm:py-3">
      {/* Select All Checkbox */}
      <div
        role="button"
        tabIndex={0}
        aria-disabled={isDeleting}
        aria-pressed={isAllSelected ? true : isPartiallySelected ? 'mixed' : false}
        aria-label={t('selectAll')}
        className="flex min-h-11 min-w-11 items-center justify-center gap-1 sm:min-h-0 sm:min-w-0 sm:gap-2 cursor-pointer shrink-0"
        onClick={onSelectAll}
        onKeyDown={(event) => {
          if (event.key !== ' ' && event.key !== 'Enter') return;
          event.preventDefault();
          onSelectAll();
        }}
      >
        {isAllSelected ? (
          <CheckSquare className="h-5 w-5 text-primary" />
        ) : isPartiallySelected ? (
          <MinusSquare className="h-5 w-5 text-primary" />
        ) : (
          <Square className="h-5 w-5 text-muted-foreground" />
        )}
        <span className="text-sm font-medium whitespace-nowrap hidden sm:inline">
          {isEverythingSelected ? t('bulkActions.all') : t('selectAll')}
        </span>
      </div>

      <div className="h-4 w-px bg-border shrink-0" />

      <span className="text-sm text-muted-foreground whitespace-nowrap shrink-0">
        {selectedCount === 0 ? (
          <span className="hidden sm:inline">{t('bulkActions.noneSelected')}</span>
        ) : selection.mode === 'all' && selection.excludedIds.size > 0 ? (
          <>
            <span className="sm:hidden">{totalItems - selection.excludedIds.size}</span>
            <span className="hidden sm:inline">{t('bulkActions.allExcept', { count: selection.excludedIds.size })}</span>
          </>
        ) : selection.mode === 'all' ? (
          <>
            <span className="sm:hidden">{t('bulkActions.allShort', { count: totalItems })}</span>
            <span className="hidden sm:inline">{t('bulkActions.allSelected', { count: totalItems })}</span>
          </>
        ) : (
          <>
            <span className="sm:hidden">{selectedCount}</span>
            <span className="hidden sm:inline">{t('selected', { count: selectedCount })}</span>
          </>
        )}
      </span>

      {canSelectAllMatching && (
        <Button
          variant="link"
          size="sm"
          className="h-11 px-1 text-xs shrink-0 sm:h-8 sm:px-0"
          onClick={onSelectAllMatching}
          disabled={isDeleting}
        >
          {t('bulkActions.selectAllMatching', { count: totalItems })}
        </Button>
      )}

      {(hasSelection || onDone) && (
        <Button
          variant="ghost"
          size="icon"
          onClick={onDone ?? onClear}
          disabled={isDeleting}
          className="text-muted-foreground h-11 w-11 sm:h-8 sm:w-8 shrink-0"
          aria-label={onDone ? tWardrobe('closet.done') : t('bulkActions.clearSelection')}
        >
          <X className="h-4 w-4" />
        </Button>
      )}

      {hasSelection && (
        <>
          {/* On a phone the actions take a row of their own. */}
          <div className="h-0 basis-full sm:h-4 sm:w-px sm:shrink-0 sm:basis-auto sm:bg-border" />
          {onReanalyze && (
            <Button
              variant="outline"
              size="icon"
              className="h-11 w-11 sm:h-8 sm:w-8 shrink-0"
              onClick={onReanalyze}
              disabled={isReanalyzing || isDeleting}
              aria-label={t('bulkActions.reanalyze')}
            >
              {isReanalyzing ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <RefreshCw className="h-4 w-4" />
              )}
            </Button>
          )}
          {onRotate && (
            <>
              <Button
                variant="outline"
                size="icon"
                className="h-11 w-11 sm:h-8 sm:w-8 shrink-0"
                onClick={() => onRotate('ccw')}
                disabled={isRotating || isDeleting}
                aria-label={t('bulkActions.rotateCcw')}
              >
                {isRotating ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <RotateCcw className="h-4 w-4" />
                )}
              </Button>
              <Button
                variant="outline"
                size="icon"
                className="h-11 w-11 sm:h-8 sm:w-8 shrink-0"
                onClick={() => onRotate('cw')}
                disabled={isRotating || isDeleting}
                aria-label={t('bulkActions.rotateCw')}
              >
                {isRotating ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <RotateCw className="h-4 w-4" />
                )}
              </Button>
            </>
          )}
          {onRedraw && <>
            <Button variant="outline" size="icon" className="h-11 w-11 sm:h-8 sm:w-8 shrink-0" disabled={isRedrawing || isDeleting}
              aria-label={tr('redraw')} onClick={() => setRedrawConfirm(true)}>
              {isRedrawing ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
            </Button>
            <RedrawConfirmation open={redrawConfirm} onOpenChange={setRedrawConfirm} count={selectedCount}
              paidRetry={retryRedraw} onRetryChange={setRetryRedraw} onConfirm={() => { setRedrawConfirm(false); onRedraw(retryRedraw); }} />
          </>}
          {onRemoveBackground && (
            <AlertDialog>
              <AlertDialogTrigger asChild>
                <Button
                  variant="outline"
                  size="icon"
                  className="h-11 w-11 sm:h-8 sm:w-8 shrink-0"
                  disabled={isRemovingBackground || isDeleting}
                  aria-label={t('bulkActions.removeBackground')}
                >
                  {isRemovingBackground ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Eraser className="h-4 w-4" />
                  )}
                </Button>
              </AlertDialogTrigger>
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>
                    {tWardrobe('bulkActions.removeBackgroundConfirmTitle', { count: selectedCount })}
                  </AlertDialogTitle>
                  <AlertDialogDescription>
                    {tWardrobe('bulkActions.removeBackgroundConfirmDescription', {
                      count: selectedCount,
                    })}
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>{t('cancel')}</AlertDialogCancel>
                  <AlertDialogAction onClick={onRemoveBackground}>
                    {t('confirm')}
                  </AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          )}
          {onExport && (
            <Button
              variant="outline"
              size="icon"
              className="h-11 w-11 sm:h-8 sm:w-8 shrink-0"
              onClick={onExport}
              disabled={isDeleting}
              aria-label={tWardrobe('actions.export')}
            >
              <Download className="h-4 w-4" />
            </Button>
          )}
          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button variant="destructive" size="icon" className="h-11 w-11 sm:h-8 sm:w-8 shrink-0" disabled={isDeleting} aria-label={t('delete')}>
                {isDeleting ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Trash2 className="h-4 w-4" />
                )}
              </Button>
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>
                  {selection.mode === 'all' && selection.excludedIds.size === 0
                    ? tDelete('bulkDelete.confirmTitleAll', { count: totalItems })
                    : tDelete('bulkDelete.confirmTitle', { count: selectedCount })}
                </AlertDialogTitle>
                <AlertDialogDescription>
                  {tDelete('bulkDelete.confirmDescription')}
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>{t('cancel')}</AlertDialogCancel>
                <AlertDialogAction
                  onClick={onDelete}
                  className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
                >
                  {t('delete')}
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </>
      )}

      {/* Pagination */}
      {pagination && totalPages > 1 && (
        <>
          <div className="h-4 w-px bg-border shrink-0" />
          <div className="flex items-center gap-0.5 sm:gap-1 shrink-0">
            <Button
              variant="ghost"
              size="icon"
              className="h-11 w-11 sm:h-8 sm:w-8 hidden sm:flex"
              disabled={pagination.page === 1}
              onClick={() => pagination.onPageChange(1)}
              aria-label={t('firstPage')}
            >
              <ChevronsLeft className="h-4 w-4" />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              className="h-11 w-11 sm:h-8 sm:w-8"
              disabled={pagination.page === 1}
              onClick={() => pagination.onPageChange(pagination.page - 1)}
              aria-label={t('previousPage')}
            >
              <ChevronLeft className="h-4 w-4" />
            </Button>
            <span className="px-1 sm:px-2 text-sm text-muted-foreground whitespace-nowrap">
              {pagination.page}/{totalPages}
            </span>
            <Button
              variant="ghost"
              size="icon"
              className="h-11 w-11 sm:h-8 sm:w-8"
              disabled={pagination.page >= totalPages}
              onClick={() => pagination.onPageChange(pagination.page + 1)}
              aria-label={t('nextPage')}
            >
              <ChevronRight className="h-4 w-4" />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              className="h-11 w-11 sm:h-8 sm:w-8 hidden sm:flex"
              disabled={pagination.page >= totalPages}
              onClick={() => pagination.onPageChange(totalPages)}
              aria-label={t('lastPage')}
            >
              <ChevronsRight className="h-4 w-4" />
            </Button>
          </div>
        </>
      )}
    </div>
  );
}
