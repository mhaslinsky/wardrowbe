'use client';

import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { Star } from 'lucide-react';
import { toast } from 'sonner';
import { StarRatingDisplay, StarRatingInput } from '@/components/shared/star-rating';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Textarea } from '@/components/ui/textarea';
import { useRateHistoryOutfit } from '@/lib/hooks/use-history';
import { useSubmitFeedback } from '@/lib/hooks/use-outfits';

export function OutfitCardRating({ outfitId, rating }: { outfitId: string; rating: number | null }) {
  const t = useTranslations('outfits.cards');
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const label = t(rating === null ? 'rate' : 'changeRating');

  return <div className="flex items-center gap-2">
    <Button type="button" variant="outline" size="sm" onClick={() => setOpen(true)}>
      <Star className="h-3 w-3 mr-1" aria-hidden="true" />
      {label}
    </Button>
    {rating !== null && <StarRatingDisplay value={rating} />}
    <Dialog open={open} onOpenChange={(next) => { if (!busy) setOpen(next); }}>
      <DialogContent>
        <DialogHeader><DialogTitle>{label}</DialogTitle></DialogHeader>
        {open && <RatingForm outfitId={outfitId} rating={rating} onBusyChange={setBusy} onDone={() => setOpen(false)} />}
      </DialogContent>
    </Dialog>
  </div>;
}

// Mounted only while the dialog is open, so a long list of cards holds no mutation each.
export function RatingForm({ outfitId, rating, wear, onBusyChange, onDone }: {
  outfitId: string;
  rating: number | null;
  // With a wear, the comment is that day's note; without one it joins the outfit's notes.
  wear?: { id: string; note: string | null };
  onBusyChange?: (busy: boolean) => void;
  onDone: () => void;
}) {
  const t = useTranslations('outfits.cards');
  const feedback = useTranslations('suggest.feedback');
  const common = useTranslations('common');
  const rate = useRateHistoryOutfit(outfitId);
  const comment = useSubmitFeedback();
  const [stars, setStars] = useState(rating);
  const [note, setNote] = useState(wear?.note ?? '');
  const [savedNote, setSavedNote] = useState(note.trim());
  const words = note.trim();

  async function run(action: () => Promise<boolean>) {
    onBusyChange?.(true);
    try {
      if (await action()) onDone();
    } finally {
      onBusyChange?.(false);
    }
  }

  // The comment goes first: a saved rating can take the card, and this form with it, off the list.
  const save = () => run(async () => {
    if (words !== savedNote) {
      try {
        await comment.mutateAsync({ outfitId, feedback: { ...(wear ? { wear_id: wear.id } : {}), comment: words } });
        setSavedNote(words);
      } catch {
        toast.error(feedback('submitError'));
        return false;
      }
    }
    return stars === rating || setRating(stars);
  });

  async function setRating(next: number | null) {
    try {
      await rate.mutateAsync(next);
      return true;
    } catch {
      toast.error(t('ratingError'));
      return false;
    }
  }

  const clear = () => run(() => setRating(null));

  return <fieldset disabled={rate.isPending || comment.isPending} className="space-y-3">
    <StarRatingInput value={stars ?? 0} onChange={setStars} />
    <Textarea aria-label={feedback('commentsOptional')} placeholder={feedback('commentsPlaceholder')} maxLength={1000} value={note} onChange={(event) => setNote(event.target.value)} />
    <div className="flex justify-end gap-2">
      {/* Clearing can take the card off the list, and an unsaved comment with it. */}
      {rating !== null && <Button type="button" variant="ghost" disabled={words !== savedNote} onClick={clear}>{t('clearRating')}</Button>}
      <Button type="button" disabled={stars === rating && words === savedNote} onClick={save}>{common('save')}</Button>
    </div>
  </fieldset>;
}
