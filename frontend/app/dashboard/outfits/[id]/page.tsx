'use client';

import { OutfitPhoto } from '@/components/outfit-photo';
import { OutfitPreview } from '@/components/outfit-preview';
import { OutfitPictureBeside } from '@/components/outfit-picture-beside';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import Image from 'next/image';
import { garmentImageUrl } from '@/lib/garment-image';
import { useParams, useRouter } from 'next/navigation';
import { useLocale, useTranslations } from 'next-intl';
import {
  BookmarkPlus,
  CalendarPlus,
  ChevronLeft,
  Loader2,
  Pencil,
  Trash2,
} from 'lucide-react';
import { toast } from 'sonner';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import { Card, CardContent } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { FeedbackDialog } from '@/components/feedback-dialog';
import { OutfitCardRating } from '@/components/outfits/outfit-card-rating';
import { OutfitRecordSections } from '@/components/outfit-record-sections';
import { useOutfitRecord } from '@/lib/hooks/use-outfit-record';
import { SourceBadge } from '@/components/shared/source-badge';
import { LineageCard } from '@/components/shared/lineage-card';
import { CloneToLookbookDialog } from '@/components/shared/clone-to-lookbook-dialog';
import { useDeleteOutfit, useOutfit } from '@/lib/hooks/use-outfits';
import { useWearToday } from '@/lib/hooks/use-studio';
import { useUserToday } from '@/lib/hooks/use-user';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import { useOccasionLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { getErrorMessage } from '@/lib/api';
import { formatRelativeDate } from '@/lib/utils';

export default function OutfitDetailPage() {
  const typeLabel = useTypeLabel();
  const t = useTranslations('outfits');
  const tc = useTranslations('common');
  const occasionLabel = useOccasionLabel();
  const getTitle = useOutfitTitle();
  const locale = useLocale();
  const router = useRouter();
  const params = useParams<{ id: string }>();
  const addressId = params?.id;

  const { data: outfit, isLoading } = useOutfit(addressId);
  // An old link answers with the outfit it merged into, and only that ID takes actions.
  const outfitId = outfit?.id;
  const { data: record, isError: recordFailed } = useOutfitRecord(outfitId);
  const deleteMutation = useDeleteOutfit();
  const wearTodayMutation = useWearToday(outfitId ?? '');
  const getUserToday = useUserToday();

  const [wearDate, setWearDate] = useState('');
  const [wearOpen, setWearOpen] = useState(false);
  const today = getUserToday();

  useEffect(() => {
    if (outfitId && outfitId !== addressId) router.replace(`/dashboard/outfits/${outfitId}`);
  }, [outfitId, addressId, router]);

  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [cloneDialogOpen, setCloneDialogOpen] = useState(false);

  const isTemplate =
    outfit !== undefined && outfit !== null && outfit.scheduled_for === null;
  const isWorn = !!outfit?.feedback?.worn_at;

  if (isLoading || !outfit) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-64" />
        <Skeleton className="h-64" />
      </div>
    );
  }

  const handleWearToday = async () => {
    if (!wearDate || wearDate > today || outfit?.unowned_item_ids?.length) return;
    try {
      const result = await wearTodayMutation.mutateAsync({ scheduled_for: wearDate });
      const alreadyLogged = (result as typeof result & { already_logged?: boolean }).already_logged;
      toast.success(t(alreadyLogged ? 'detail.alreadyLogged' : 'detail.wearSaved'));
      setWearOpen(false);
      router.push(`/dashboard/outfits/${result.id}`);
    } catch (error) {
      toast.error(getErrorMessage(error, t('detail.wearDateError')));
    }
  };

  const handleDelete = async () => {
    if (!confirm(t('detail.deleteConfirm'))) return;
    try {
      await deleteMutation.mutateAsync(outfit.id);
      toast.success(t('detail.deleted'));
      router.push('/dashboard/outfits');
    } catch (error) {
      toast.error(getErrorMessage(error, t('detail.deleteError')));
    }
  };

  const title = getTitle(outfit);
  const itemGrid = (
    <div className={outfit.card_image_url ? 'grid grid-cols-2 gap-3' : 'grid grid-cols-3 sm:grid-cols-4 md:grid-cols-5 gap-3'}>
      {outfit.items.map((item) => (
        <Link
          key={item.id}
          href={`/dashboard/wardrobe?item=${item.id}`}
          className="group"
        >
          <div className="relative aspect-square rounded-lg overflow-hidden border bg-muted">
            {garmentImageUrl(item, 'card') ? (
              <Image
                src={garmentImageUrl(item, 'card')!}
                alt={item.name || typeLabel(item.type)}
                fill
                className="object-contain"
                sizes="(max-width: 640px) 33vw, 20vw"
              />
            ) : (
              <div className="w-full h-full flex items-center justify-center">
                <span className="text-xs text-muted-foreground">
                  {typeLabel(item.type)}
                </span>
              </div>
            )}
          </div>
          {item.needs_wash && <Badge>{t('cards.inTheWash')}</Badge>}
          <p className="text-xs text-muted-foreground mt-1 truncate">
            {item.name || typeLabel(item.type)}
          </p>
          {record?.ride_along_item_ids.includes(item.id) && (
            <Badge variant="outline">{t('record.rideAlong')}</Badge>
          )}
        </Link>
      ))}
    </div>
  );

  return (
    <div className="space-y-6 max-w-4xl mx-auto">
      <div className="flex items-center justify-between gap-4">
        <Button variant="ghost" size="sm" asChild>
          <Link href="/dashboard/outfits">
            <ChevronLeft className="h-4 w-4 mr-1" />
            {t('detail.backToOutfits')}
          </Link>
        </Button>
      </div>

      <div>
        <h1 className="text-2xl font-bold tracking-tight capitalize">{title}</h1>
        <div className="flex items-center gap-2 mt-2">
          <Badge variant="outline" className="capitalize">
            {occasionLabel(outfit.occasion)}
          </Badge>
          <SourceBadge source={outfit.source} />
          <span className="text-sm text-muted-foreground">
            {outfit.scheduled_for
              ? formatRelativeDate(outfit.scheduled_for, locale, getUserToday())
              : outfit.saved_at && t('detail.lookbookTemplate')}
          </span>
        </div>

        {/* AI reasoning */}
        {((outfit.name && outfit.reasoning) ||
          (outfit.highlights && outfit.highlights.length > 0)) && (
          <div className="mt-2 space-y-1.5 text-xs flex-1">
            {outfit.name && outfit.reasoning && (
              <p className="font-medium text-foreground break-words">{outfit.reasoning}</p>
            )}
            {outfit.highlights && outfit.highlights.length > 0 && (
              <ul className="space-y-0.5">
                {outfit.highlights.slice(0, 3).map((highlight, index) => (
                  <li key={index} className="flex items-start gap-1.5 text-muted-foreground">
                    <span className="text-primary">•</span>
                    <span>{highlight}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {/* Styling tip */}
        {outfit.style_notes && (
          <div className="mt-2 p-2 bg-muted rounded border text-xs">
            <p className="text-muted-foreground">
              <span className="font-medium text-foreground">{t('detail.stylingTip')}</span>{' '}
              {outfit.style_notes}
            </p>
          </div>
        )}

      </div>

      <LineageCard outfit={outfit} />

      {(record?.notes ?? outfit.notes) && (
        <p className="rounded-lg border p-3 text-sm whitespace-pre-line">{record?.notes ?? outfit.notes}</p>
      )}

      <Card>
        <CardContent className="p-4">
          <h2 className="text-sm font-semibold text-muted-foreground mb-3 uppercase tracking-wide">
            {t('detail.items', { count: outfit.items.length })}
          </h2>
          <OutfitPreview key={outfit.id} outfitId={outfit.id} detail hasRealPhoto={Boolean(outfit.selfie_photo)} cardImageUrl={outfit.card_image_url} cardImageIsPreview={outfit.card_image_choice === 'preview'}>
            <OutfitPictureBeside src={outfit.card_image_url} alt={title} pictureClassName="min-h-64">{itemGrid}</OutfitPictureBeside>
          </OutfitPreview>
          {outfit.card_image_url ? <details className="mt-4">
            <summary className="cursor-pointer text-sm">{t('photo.title')}</summary>
            <OutfitPhoto outfit={outfit} />
          </details> : <OutfitPhoto outfit={outfit} />}
        </CardContent>
      </Card>

      {!!outfit.unowned_item_ids?.length && <p role="status" className="rounded-lg border p-3">{t('cards.unbought')}</p>}
      <Dialog open={wearOpen} onOpenChange={setWearOpen}>
        <DialogContent>
          <DialogHeader><DialogTitle>{t('detail.wearOn')}</DialogTitle></DialogHeader>
          <Label htmlFor="wear-date">{t('detail.wearDate')}</Label>
          <Input id="wear-date" type="date" value={wearDate} max={today}
            onChange={(event) => setWearDate(event.target.value)} />
          <DialogFooter>
            <Button variant="outline" onClick={() => setWearOpen(false)}>{tc('cancel')}</Button>
            <Button onClick={handleWearToday} disabled={!!outfit.unowned_item_ids?.length || !wearDate || wearDate > today || wearTodayMutation.isPending}>
              {t('detail.logWear')}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <div className="flex flex-wrap gap-2">
        <OutfitCardRating outfitId={outfit.id} rating={record ? record.rating : outfit.feedback?.rating ?? null} />
        <Button variant="outline" size="sm" onClick={() => setFeedbackOpen(true)}>
          {t('detail.addNote')}
        </Button>
        {(isTemplate || !!outfit.saved_at) && (
          <Button onClick={() => { setWearDate(getUserToday()); setWearOpen(true); }} disabled={!!outfit.unowned_item_ids?.length || wearTodayMutation.isPending}>
            {wearTodayMutation.isPending ? (
              <Loader2 className="h-4 w-4 mr-2 animate-spin" />
            ) : (
              <CalendarPlus className="h-4 w-4 mr-2" />
            )}
            {t('detail.wearOn')}
          </Button>
        )}
        {!outfit.saved_at && (
          <Button variant="outline" onClick={() => setCloneDialogOpen(true)} disabled={!!outfit.unowned_item_ids?.length}>
            <BookmarkPlus className="h-4 w-4 mr-2" />
            {t('detail.saveToLookbook')}
          </Button>
        )}
        {!isWorn && (
          <Button variant="outline" asChild>
            <Link href={`/dashboard/outfits/new?edit=${outfit.id}`}>
              <Pencil className="h-4 w-4 mr-2" />
              {tc('edit')}
            </Link>
          </Button>
        )}
        <Button
          variant="outline"
          className="text-destructive hover:text-destructive"
          onClick={handleDelete}
          disabled={deleteMutation.isPending}
        >
          <Trash2 className="h-4 w-4 mr-2" />
          {tc('delete')}
        </Button>
      </div>

      {recordFailed && <p role="alert" className="text-sm text-destructive">{t('record.loadError')}</p>}
      {record && (
        <OutfitRecordSections
          record={record}
          outfitId={outfit.id}
          shownPhotoUrl={outfit.card_image_choice === 'preview' && outfit.card_image_url ? undefined : outfit.selfie_photo?.image_url}
        />
      )}

      {/* An unworn note is appended, so its field starts empty. */}
      {feedbackOpen && <FeedbackDialog outfit={{ id: outfit.id, items: outfit.items, feedback: isWorn ? outfit.feedback : null }} open noteOnly onClose={() => setFeedbackOpen(false)} />}

      {!outfit.saved_at && (
        <CloneToLookbookDialog
          open={cloneDialogOpen}
          sourceOutfitId={outfit.id}
          sourceOccasion={outfit.occasion}
          onClose={() => setCloneDialogOpen(false)}
          onSuccess={(newId) => router.push(`/dashboard/outfits/${newId}`)}
        />
      )}
    </div>
  );
}
