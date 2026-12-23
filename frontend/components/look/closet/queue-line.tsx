'use client';

import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { deriveQueueSummary, useBulkCancelAnalysis } from '@/lib/hooks/use-items';
import type { Item, TaggingProgress } from '@/lib/types';

const WORD_BUTTON = 'min-h-11 min-w-11 font-title text-label uppercase underline underline-offset-4 disabled:opacity-50';

/** What the analyzer is doing, in one quiet line under the groups. */
export function QueueLine({ progress, items, dismissed, onOpenQueue }: {
  progress: TaggingProgress | undefined;
  items: Item[];
  dismissed: Set<string>;
  onOpenQueue: () => void;
}) {
  const t = useTranslations('wardrobe');
  const cancel = useBulkCancelAnalysis();
  // Wardrobe-wide, from the server: the loaded pieces are only a part of it.
  const queued = progress?.queued ?? 0;
  const analyzing = progress?.analyzing ?? 0;
  // Dismissal is keyed on `${id}:${updated_at}`, so failures not yet loaded stay counted.
  const dismissedHere = items.filter(
    (item) => item.status === 'error' && !item.processing_kind && dismissed.has(`${item.id}:${item.updated_at}`),
  ).length;
  const failed = Math.max(0, (progress?.failed ?? 0) - dismissedHere);
  if (queued === 0 && analyzing === 0 && failed === 0) return null;
  const summary = deriveQueueSummary(progress);

  const cancelAll = async () => {
    try {
      const result = await cancel.mutateAsync({ select_all: true });
      if (result.cancelled > 0) toast.success(t('bulkActions.cancelAllQueued', { count: result.cancelled }));
      if (result.errors.length > 0) toast.error(t('bulkActions.cancelAllError'));
    } catch {
      toast.error(t('bulkActions.cancelAllError'));
    }
  };

  return (
    <div className="flex flex-wrap items-center gap-x-3 text-label font-normal tracking-normal text-muted-foreground">
      {analyzing > 0 && (
        <span>
          {summary.batchTotal > 0
            ? t('ai.analyzingProgress', { count: analyzing, percent: summary.percentComplete })
            : t('ai.analyzingCount', { count: analyzing })}
        </span>
      )}
      {queued > 0 && <span>{t('ai.queuedCount', { count: queued })}</span>}
      {failed > 0 && <span className="text-danger">{t('ai.failedCount', { count: failed })}</span>}
      <button type="button" className={WORD_BUTTON} onClick={onOpenQueue}>{t('ai.queue.open')}</button>
      {(queued > 0 || analyzing > 0) && (
        <button type="button" className={WORD_BUTTON} disabled={cancel.isPending} onClick={cancelAll}>
          {t('ai.cancelAll')}
        </button>
      )}
    </div>
  );
}
