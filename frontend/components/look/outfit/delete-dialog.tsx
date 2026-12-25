'use client';

import { useTranslations } from 'next-intl';
import { toast } from 'sonner';

import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { getErrorMessage } from '@/lib/api';
import { useDeleteOutfit } from '@/lib/hooks/use-outfits';
import { isHasWearsError } from '@/lib/studio/errors';

/** Asks before an outfit is deleted, and says when that undoes its wears too. */
export function DeleteOutfitDialog({ outfitId, wears, open, onOpenChange, onDeleted }: {
  outfitId: string;
  wears: number;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDeleted: () => void;
}) {
  const t = useTranslations('outfits.detail');
  const common = useTranslations('common');
  const deletion = useDeleteOutfit();

  const confirmDelete = async () => {
    try {
      await deletion.mutateAsync({ outfitId, undoWears: wears > 0 });
      toast.success(t('deleted'));
      onOpenChange(false);
      onDeleted();
    } catch (error) {
      // Worn since this page read its wears: the box stays open, and its text changes to the new count.
      if (isHasWearsError(error)) {
        toast.error(t('deleteError'));
        return;
      }
      onOpenChange(false);
      toast.error(getErrorMessage(error, t('deleteError')));
    }
  };

  return (
    <AlertDialog open={open} onOpenChange={(next) => { if (!deletion.isPending) onOpenChange(next); }}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{t('deleteTitle')}</AlertDialogTitle>
          <AlertDialogDescription>{wears > 0 ? t('deleteWorn', { count: wears }) : t('deleteFinal')}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel className="min-h-11" disabled={deletion.isPending}>{common('cancel')}</AlertDialogCancel>
          <Button variant="destructive" className="min-h-11" disabled={deletion.isPending} onClick={() => void confirmDelete()}>{t('deleteYes')}</Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
