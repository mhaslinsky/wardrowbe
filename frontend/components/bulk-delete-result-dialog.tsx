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
}

export function BulkDeleteResultDialog({
  result,
  onClose,
  onArchiveAll,
}: {
  result: BulkDeleteResult | null;
  onClose: () => void;
  onArchiveAll: (ids: string[]) => void;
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
                <p>{t('archive.deleted', { count: result.deleted })}</p>
                <p>{t('archive.archiveOnly', { count: result.archiveIds.length })}</p>
                <p>{t('archive.failed', { count: result.failed })}</p>
              </div>
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t('archive.close')}</AlertDialogCancel>
            {!result.alreadyArchived && (
              <AlertDialogAction onClick={() => onArchiveAll(result.archiveIds)}>
                {t('archive.all')}
              </AlertDialogAction>
            )}
          </AlertDialogFooter>
        </AlertDialogContent>
      )}
    </AlertDialog>
  );
}
