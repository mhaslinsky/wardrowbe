'use client';

import { useTranslations } from 'next-intl';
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

export interface BulkDeleteResult {
  deleted: number;
  failed: number;
  archiveIds: string[];
  alreadyArchived: boolean;
  skipped: number;
  /** The list view the delete was started from. */
  view: string;
}

export function BulkDeleteResultDialog({
  result,
  onClose,
  onArchiveAll,
  isArchiving,
}: {
  result: BulkDeleteResult | null;
  onClose: () => void;
  onArchiveAll: (ids: string[], view: string) => void;
  isArchiving: boolean;
}) {
  const t = useTranslations('wardrobe');

  return (
    <AlertDialog open={!!result} onOpenChange={(open) => !open && onClose()}>
      {result && (
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t('archive.resultTitle')}</AlertDialogTitle>
            <AlertDialogDescription asChild>
              <div>
                {result.deleted > 0 && <p>{t('archive.deleted', { count: result.deleted })}</p>}
                <p>
                  {t(result.alreadyArchived ? 'archive.stays' : 'archive.archiveOnly', {
                    count: result.archiveIds.length,
                  })}
                </p>
                {result.failed > 0 && <p>{t('archive.failed', { count: result.failed })}</p>}
                {result.skipped > 0 && <p>{t('archive.skipped', { count: result.skipped })}</p>}
              </div>
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t('archive.close')}</AlertDialogCancel>
            {!result.alreadyArchived && (
              <AlertDialogAction
                disabled={isArchiving}
                onClick={() => onArchiveAll(result.archiveIds, result.view)}
              >
                {t('archive.all')}
              </AlertDialogAction>
            )}
          </AlertDialogFooter>
        </AlertDialogContent>
      )}
    </AlertDialog>
  );
}
