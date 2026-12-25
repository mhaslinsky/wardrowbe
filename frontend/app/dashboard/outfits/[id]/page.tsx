'use client';

import { OutfitPhoto } from '@/components/outfit-photo';
import { OutfitPreview } from '@/components/outfit-preview';
import { ActionBar, type BarAction } from '@/components/look/action-bar';
import { FreshOrWash } from '@/components/look/fresh-or-wash';
import { OutfitPicture } from '@/components/look/outfit/picture';
import { FramedPicture } from '@/components/look/outfit/picture-frame';
import { OutfitPieces } from '@/components/look/outfit/pieces';
import { OutfitStars } from '@/components/look/outfit/rating';
import { DeleteOutfitDialog } from '@/components/look/outfit/delete-dialog';
import { useLatestRating } from '@/lib/hooks/use-latest-rating';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { useLocale, useTranslations } from 'next-intl';
import {
  ArrowLeft,
  MoreHorizontal,
} from 'lucide-react';
import { toast } from 'sonner';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Skeleton } from '@/components/ui/skeleton';
import { FeedbackDialog } from '@/components/feedback-dialog';
import { OutfitRecordSections, WEARS_ID } from '@/components/outfit-record-sections';
import { useOutfitRecord } from '@/lib/hooks/use-outfit-record';
import { LineageCard } from '@/components/shared/lineage-card';
import { CloneToLookbookDialog } from '@/components/shared/clone-to-lookbook-dialog';
import { useOutfit } from '@/lib/hooks/use-outfits';
import { useLoggedWear } from '@/lib/hooks/use-logged-wear';
import { useWearToday } from '@/lib/hooks/use-studio';
import { useOutfitPreview } from '@/lib/hooks/use-outfit-preview';
import { useUserToday } from '@/lib/hooks/use-user';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import { useOccasionLabel } from '@/lib/hooks/use-translated-constants';
import { PREVIEW_PHOTO_ADDRESS } from '@/lib/places';
import { getErrorMessage } from '@/lib/api';
import { formatDate, formatRelativeDate } from '@/lib/utils';

export default function OutfitDetailPage() {
  const t = useTranslations('outfits');
  const tc = useTranslations('common');
  const tp = useTranslations('outfits.preview');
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
  const wearTodayMutation = useWearToday(outfitId ?? '');
  const getUserToday = useUserToday();
  const { wear, logged } = useLoggedWear(`/dashboard/outfits/${addressId}`);
  // Reading only: a picture is drawn when the person asks for one.
  const { preview, drawing, pending, error: drawFailed, missingPhoto, draw } = useOutfitPreview(outfitId ?? '');

  const saved = record ? record.rating : outfit?.feedback?.rating ?? null;
  const { rating, save: saveRating } = useLatestRating(outfitId ?? '', saved, () => toast.error(t('cards.ratingError')));

  const [wearDate, setWearDate] = useState('');
  const [wearOpen, setWearOpen] = useState(false);
  const today = getUserToday();

  useEffect(() => {
    if (outfitId && outfitId !== addressId) router.replace(`/dashboard/outfits/${outfitId}`);
  }, [outfitId, addressId, router]);

  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const toWears = useRef(false);
  const [cloneDialogOpen, setCloneDialogOpen] = useState(false);

  const isTemplate =
    outfit !== undefined && outfit !== null && outfit.scheduled_for === null;

  if (isLoading || !outfit) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-64" />
        <Skeleton className="h-64" />
      </div>
    );
  }

  const logWear = async (date: string) => {
    if (!date || date > getUserToday() || outfit?.unowned_item_ids?.length) return;
    try {
      const result = await wearTodayMutation.mutateAsync({ scheduled_for: date });
      logged(result, date, result.id === addressId ? undefined : `/dashboard/outfits/${result.id}`);
      toast.success(t(result.already_logged ? 'detail.alreadyLogged' : 'detail.wearSaved'));
      setWearOpen(false);
      router.push(`/dashboard/outfits/${result.id}`);
    } catch (error) {
      toast.error(getErrorMessage(error, t('detail.wearDateError')));
    }
  };

  const title = getTitle(outfit);
  // A suggested name is the reasoning line with its quotes and full stop trimmed.
  const ends = /^[\s"'`“”„‘’‚«»‹›「」『』]+|[\s"'`“”„‘’‚«»‹›「」『』.!。]+$/g;
  const words = (line: string) => line.replace(ends, '').toLowerCase();
  const own = outfit.selfie_photo;
  // The person's own photo, then the AI picture, then the pieces alone.
  const picture = own ?? preview ?? null;
  // The empty frame stands beside the pieces while the first picture is drawn.
  const beside = !!picture || drawing;
  const unbought = !!outfit.unowned_item_ids?.length;
  const canWear = isTemplate || !!outfit.saved_at;
  const rideAlongIds = record?.ride_along_item_ids ?? [];
  const notes = record?.notes ?? outfit.notes;

  const day = (value: string, weekday?: 'long') =>
    formatDate(value, locale, {
      ...(weekday ? { weekday } : {}),
      month: 'short',
      day: 'numeric',
      ...(value.slice(0, 4) === today.slice(0, 4) ? {} : { year: 'numeric' }),
    });
  const [lastWorn, ...earlier] = Array.from(new Set((record?.wears ?? []).map((wear) => wear.local_date)));

  const seeItOnMe: BarAction = { label: tp(drawing ? 'drawing' : 'see'), onClick: () => void draw(), disabled: pending };
  const edit = `/dashboard/outfits/new?edit=${outfit.id}`;
  const openWearOn = () => { setWearDate(getUserToday()); setWearOpen(true); };

  return (
    <div className="mx-auto -mt-3 max-w-6xl space-y-2 lg:mt-0 lg:space-y-4">
      <div className="flex items-center justify-between gap-4">
        <Link href="/dashboard/history" className="flex min-h-11 items-center gap-2 font-title text-action uppercase">
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          {t('detail.history')}
        </Link>
        <DropdownMenu modal={false}>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon" className="h-11 w-11" aria-label={t('detail.more')}>
              <MoreHorizontal className="h-5 w-5" aria-hidden="true" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent
            align="end"
            onCloseAutoFocus={(event) => {
              if (!toWears.current) return;
              toWears.current = false;
              // Focus would go back to the menu button and scroll the list away again.
              event.preventDefault();
              const list = document.getElementById(WEARS_ID);
              list?.focus({ preventScroll: true });
              list?.scrollIntoView();
            }}
            className="max-h-[var(--radix-dropdown-menu-content-available-height)] overflow-y-auto [&>*]:min-h-11">
            {canWear && (
              <DropdownMenuItem disabled={unbought || wearTodayMutation.isPending} onSelect={openWearOn}>{t('detail.wearOn')}</DropdownMenuItem>
            )}
            {picture && !preview && (
              <DropdownMenuItem disabled={pending} onSelect={() => void draw()}>{tp('see')}</DropdownMenuItem>
            )}
            {!picture && <DropdownMenuItem asChild><Link href={edit}>{tc('edit')}</Link></DropdownMenuItem>}
            <DropdownMenuItem asChild={!unbought} disabled={unbought}>
              {unbought ? t('detail.newFromThis') : <Link href={`/dashboard/outfits/new?from=${outfit.id}`}>{t('detail.newFromThis')}</Link>}
            </DropdownMenuItem>
            {rating !== null && (
              <DropdownMenuItem onSelect={() => void saveRating(null)}>{t('cards.clearRating')}</DropdownMenuItem>
            )}
            <DropdownMenuItem onSelect={() => setFeedbackOpen(true)}>{t('detail.addNote')}</DropdownMenuItem>
            {!outfit.saved_at && (
              <DropdownMenuItem disabled={unbought} onSelect={() => setCloneDialogOpen(true)}>{t('detail.saveToLookbook')}</DropdownMenuItem>
            )}
            {!!lastWorn && (
              <DropdownMenuItem onSelect={() => { toWears.current = true; }}>{t('record.undoAWear')}</DropdownMenuItem>
            )}
            <DropdownMenuItem asChild><Link href="/dashboard/outfits">{t('detail.backToOutfits')}</Link></DropdownMenuItem>
            <DropdownMenuItem className="text-destructive" onSelect={() => setDeleteOpen(true)}>{tc('delete')}</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      <FreshOrWash wear={wear} />

      <div className={beside ? 'grid gap-4 lg:grid-cols-[auto_minmax(0,1fr)] lg:items-start lg:gap-8' : 'grid gap-4 lg:grid-cols-2 lg:items-start lg:gap-8'}>
        <div className="-mx-4 min-w-0 sm:mx-0">
          {beside ? (
            <OutfitPicture
              src={picture?.medium_url || picture?.image_url}
              full={picture?.image_url}
              alt={own ? t('photo.title') : t('photo.preview')}
              drawn={!own}
              drawing={drawing && !own}
            >
              <OutfitPieces items={outfit.items} rideAlongIds={rideAlongIds} layout="column" />
            </OutfitPicture>
          ) : (
            <OutfitPieces items={outfit.items} rideAlongIds={rideAlongIds} layout="grid" />
          )}
        </div>

        <div className="min-w-0 space-y-4 [&_section_button]:min-h-11">
          {/* One set of actions: a bar at the thumb on a phone, the head of this column on a computer. */}
          <ActionBar
            className="lg:static lg:h-11 lg:px-0 lg:pb-0 lg:[&>*]:border"
            first={canWear ? { label: t('detail.wearToday'), onClick: () => void logWear(getUserToday()), disabled: unbought || wearTodayMutation.isPending, main: true } : undefined}
            second={picture ? { label: tc('edit'), href: edit } : seeItOnMe}
          />
          {own && drawing && <FramedPicture src={preview?.medium_url || preview?.image_url} alt={t('photo.preview')} drawn drawing className="[--tall:18rem]" />}
          <div className="space-y-2">
            <h1 className="break-words text-title uppercase">{title}</h1>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                {lastWorn && <p className="text-text font-semibold">{day(lastWorn, 'long')}</p>}
                {earlier.length > 0 && (
                  <p className="text-action tracking-normal text-muted-foreground">
                    {t('detail.alsoWorn', { dates: earlier.slice(0, 3).map((value) => day(value)).join(', ') })}
                  </p>
                )}
                {record && !lastWorn && <p className="text-text text-muted-foreground">{t('detail.notWornYet')}</p>}
              </div>
              <OutfitStars rating={rating} onRate={(next) => void saveRating(next)} />
            </div>
            {notes && <p className="whitespace-pre-line break-words text-text">{notes}</p>}
          </div>

          {unbought && <p role="status" className="rounded-lg border p-3">{t('cards.unbought')}</p>}
          {!preview && missingPhoto && <Link className="block text-sm underline" href={PREVIEW_PHOTO_ADDRESS}>{tp('addPhoto')}</Link>}
          {!preview && drawFailed && <p role="alert" className="text-sm text-destructive">{tp('failed')}</p>}

          <p className="text-sm text-muted-foreground">
            <span className="capitalize">{occasionLabel(outfit.occasion)}</span>
            {outfit.scheduled_for && !lastWorn && ` · ${formatRelativeDate(outfit.scheduled_for, locale, today)}`}
          </p>

          {outfit.name && outfit.reasoning && words(outfit.name) !== words(outfit.reasoning) && <p className="break-words text-sm font-medium">{outfit.reasoning}</p>}
          {outfit.highlights && outfit.highlights.length > 0 && (
            <ul className="list-disc space-y-0.5 pl-4 text-sm text-muted-foreground">
              {outfit.highlights.slice(0, 3).map((highlight, index) => <li key={index}>{highlight}</li>)}
            </ul>
          )}
          {outfit.style_notes && (
            <p className="rounded-lg bg-muted p-3 text-sm text-muted-foreground">
              <span className="font-medium text-foreground">{t('detail.stylingTip')}</span>{' '}
              {outfit.style_notes}
            </p>
          )}

          <LineageCard outfit={outfit} />

          {preview && (
            <div className="[&_button]:min-h-11">
              <OutfitPreview
                key={outfit.id}
                outfitId={outfit.id}
                detail
                hasRealPhoto={Boolean(own)}
                cardImageUrl={picture ? picture.medium_url || picture.image_url : null}
                cardImageIsPreview={!own}
              />
            </div>
          )}

          {picture ? (
            <details>
              <summary className="flex min-h-11 cursor-pointer items-center text-sm">{t('photo.title')}</summary>
              <OutfitPhoto outfit={outfit} />
            </details>
          ) : (
            <OutfitPhoto outfit={outfit} />
          )}

          {recordFailed && <p role="alert" className="text-sm text-destructive">{t('record.loadError')}</p>}
          {record && <OutfitRecordSections record={record} outfitId={outfit.id} shownPhotoUrl={outfit.card_image_choice === 'preview' && outfit.card_image_url ? undefined : own?.image_url} />}
        </div>
      </div>

      <Dialog open={wearOpen} onOpenChange={setWearOpen}>
        <DialogContent>
          <DialogHeader><DialogTitle>{t('detail.wearOn')}</DialogTitle></DialogHeader>
          <Label htmlFor="wear-date">{t('detail.wearDate')}</Label>
          <Input id="wear-date" type="date" value={wearDate} max={today}
            onChange={(event) => setWearDate(event.target.value)} />
          <DialogFooter>
            <Button variant="outline" onClick={() => setWearOpen(false)}>{tc('cancel')}</Button>
            <Button onClick={() => void logWear(wearDate)} disabled={!!outfit.unowned_item_ids?.length || !wearDate || wearDate > today || wearTodayMutation.isPending}>
              {t('detail.logWear')}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      {/* This note joins the outfit's notes, so its field starts empty. */}
      {feedbackOpen && <FeedbackDialog outfit={{ id: outfit.id, items: outfit.items, feedback: null }} open noteOnly onClose={() => setFeedbackOpen(false)} />}

      <DeleteOutfitDialog
        outfitId={outfit.id}
        wears={record?.wears.length ?? 0}
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        onDeleted={() => router.push('/dashboard/outfits')}
      />

      {!outfit.saved_at && (
        <CloneToLookbookDialog
          open={cloneDialogOpen}
          sourceOutfitId={outfit.id}
          sourceOccasion={outfit.occasion}
          sourceName={outfit.name}
          onClose={() => setCloneDialogOpen(false)}
          onSuccess={(newId) => router.push(`/dashboard/outfits/${newId}`)}
        />
      )}
    </div>
  );
}
