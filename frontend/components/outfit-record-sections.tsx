'use client';

import Link from 'next/link';
import { useLocale, useTranslations } from 'next-intl';
import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { toast } from 'sonner';
import { FeedbackDialog } from '@/components/feedback-dialog';
import { StarRatingDisplay } from '@/components/shared/star-rating';
import { Button } from '@/components/ui/button';
import { PhotoButton } from '@/components/photo-button';
import { api } from '@/lib/api';
import { invalidateOutfitCaches } from '@/lib/hooks/cache-invalidation';
import { queryKeys } from '@/lib/hooks/query-keys';
import type { OutfitRecordDetail, RecordPhoto } from '@/lib/hooks/use-outfit-record';
import { useUndoHistoryWear, type WashItem } from '@/lib/hooks/use-history';
import { WashedQuestion } from '@/components/undo-wear-actions';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { formatDate } from '@/lib/utils';

export const WEARS_ID = 'wears';

function Section({ title, id, children }: { title: string; id?: string; children: React.ReactNode }) {
  return (
    <section id={id} tabIndex={id ? -1 : undefined} className="scroll-mt-20 space-y-3 border-t pt-4 outline-none">
      <h2 className="font-title text-action uppercase text-muted-foreground">{title}</h2>
      {children}
    </section>
  );
}

function Photos({ photos, alt, removing, onRemove }: {
  photos: RecordPhoto[];
  alt: string;
  removing: boolean;
  onRemove: (id: string) => void;
}) {
  const t = useTranslations('outfits.photo');
  if (!photos.length) return null;
  return (
    <div className="flex flex-wrap gap-2">
      {photos.map((photo) => (
        <div key={photo.id} className="space-y-1">
          <PhotoButton src={photo.urls.image_url || photo.urls.medium_url || ''} alt={alt} className="block">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={photo.urls.medium_url || photo.urls.image_url} alt={alt} className="max-h-48 rounded-lg bg-muted object-contain" />
          </PhotoButton>
          <Button variant="ghost" size="sm" disabled={removing} onClick={() => onRemove(photo.id)}>{t('remove')}</Button>
        </div>
      ))}
    </div>
  );
}

function UndoWear({ wearId, outfitId, date }: { wearId: string; outfitId: string; date: string }) {
  const t = useTranslations('outfits.record');
  const text = useTranslations('outfits.day');
  const history = useTranslations('history.card');
  const undo = useUndoHistoryWear(wearId, outfitId);
  const [washed, setWashed] = useState<WashItem[]>([]);
  // The row stays until the wears are read again.
  const [undone, setUndone] = useState(false);
  const run = async (washedItemIds?: string[]) => {
    try {
      const result = await undo.mutateAsync(washedItemIds);
      if ('washedItems' in result) {
        setWashed(result.washedItems);
        return;
      }
      setUndone(true);
      setWashed([]);
      toast.success(text(result.learning_stale ? 'learningStale' : 'undone'));
    } catch {
      toast.error(history('undoError'));
    }
  };
  return (
    <>
      <Button variant="ghost" size="sm" aria-label={t('undoWearOn', { date })} disabled={undone || undo.isPending} onClick={() => void run()}>{t('undoWear')}</Button>
      <WashedQuestion items={washed} disabled={undo.isPending} pending={undo.isPending} onConfirm={(ids) => void run(ids)} onClose={() => setWashed([])} />
    </>
  );
}

export function OutfitRecordSections({ record, outfitId, shownPhotoUrl }: {
  record: OutfitRecordDetail;
  outfitId: string;
  shownPhotoUrl?: string;
}) {
  const t = useTranslations('outfits.record');
  const detail = useTranslations('outfits.detail');
  const typeLabel = useTypeLabel();
  const locale = useLocale();
  const photoText = useTranslations('outfits.photo');
  const client = useQueryClient();
  const [removing, setRemoving] = useState(false);
  // The dialog resets its text when this object changes, so it is made once per opening.
  const [noted, setNoted] = useState<{ id: string; feedback: { rating: null; comment: string | null } }>();
  const removePhoto = async (photoId: string) => {
    setRemoving(true);
    try {
      await api.delete(`/outfits/${record.id}/photo?photo_id=${photoId}`);
      invalidateOutfitCaches(client, outfitId);
      // The photo can also sit on a copy's page or its record's.
      client.invalidateQueries({ queryKey: queryKeys.everyOutfit });
    } catch {
      toast.error(photoText('failed'));
    } finally {
      setRemoving(false);
    }
  };
  const day = (value: string) =>
    formatDate(value, locale, { month: 'short', day: 'numeric', year: 'numeric' });
  const nameOf = (item: { type: string; name: string | null }) => item.name || typeLabel(item.type);
  const notShownAbove = (photo: RecordPhoto) => photo.urls.image_url !== shownPhotoUrl;
  const otherPhotos = record.photos.filter(notShownAbove);

  return (
    <>
      {otherPhotos.length > 0 && (
        <Section title={t('photos')}>
          <Photos photos={otherPhotos} alt={t('photos')} removing={removing} onRemove={removePhoto} />
        </Section>
      )}

      {record.wears.length > 0 && (
        <Section id={WEARS_ID} title={detail('wornCount', { count: record.wears.length })}>
          <ul className="space-y-3">
            {record.wears.map((wear) => (
              <li key={wear.id} className="space-y-2 rounded-lg border p-3">
                <p className="text-sm font-medium">{day(wear.local_date)}</p>
                <ul className="flex flex-wrap gap-3">
                  {wear.items.map((item) => (
                    <li key={item.id} className="flex items-center gap-1 text-xs text-muted-foreground">
                      {item.thumbnail_url && (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img src={item.thumbnail_url} alt="" className="h-8 w-8 rounded bg-muted object-contain" />
                      )}
                      <span>{nameOf(item)}</span>
                    </li>
                  ))}
                </ul>
                {wear.note && <p className="text-sm whitespace-pre-line">{wear.note}</p>}
                <Button variant="ghost" size="sm" aria-label={t('addNoteFor', { date: day(wear.local_date) })} onClick={() => setNoted({ id: wear.id, feedback: { rating: null, comment: wear.note } })}>{detail('addNote')}</Button>
                <UndoWear wearId={wear.id} outfitId={outfitId} date={day(wear.local_date)} />
                {wear.modification_notes && (
                  <p className="text-sm text-muted-foreground whitespace-pre-line">{wear.modification_notes}</p>
                )}
                <Photos photos={wear.photos.filter(notShownAbove)} alt={t('wearPhoto', { date: day(wear.local_date) })} removing={removing} onRemove={removePhoto} />
              </li>
            ))}
          </ul>
        </Section>
      )}

      {noted && <FeedbackDialog outfit={{ id: outfitId, items: [], feedback: noted.feedback }} wearId={noted.id} open noteOnly onClose={() => setNoted(undefined)} />}

      {record.suggested_dates.length > 0 && (
        <Section title={t('suggested')}>
          <ul className="space-y-1">
            {record.suggested_dates.map((suggestion) => (
              <li key={suggestion.id} className="flex justify-between gap-2 text-sm">
                <span>{day(suggestion.suggested_for)}</span>
                <span className="text-muted-foreground">{t(`status.${suggestion.status}`)}</span>
              </li>
            ))}
          </ul>
        </Section>
      )}

      {record.similar.length > 0 && (
        <Section title={t('similar')}>
          <ul className="space-y-2">
            {record.similar.map((other) => {
              const removed = record.pieces.filter((piece) => other.removed_item_ids.includes(piece.id));
              return (
                <li key={other.id}>
                  <Link href={`/dashboard/outfits/${other.id}`} className="flex items-center justify-between gap-2 rounded-lg border px-3 py-2 hover:bg-muted/50">
                    <span className="text-sm">
                      <span className="block">{other.name || t('unnamed')}</span>
                      <span className="block text-xs text-muted-foreground">
                        {[
                          ...other.added_items.map((item) => `+ ${nameOf(item)}`),
                          ...removed.map((item) => `− ${nameOf(item)}`),
                        ].join(', ')}
                      </span>
                    </span>
                    {other.rating !== null && <StarRatingDisplay value={other.rating} />}
                  </Link>
                </li>
              );
            })}
          </ul>
        </Section>
      )}
    </>
  );
}
