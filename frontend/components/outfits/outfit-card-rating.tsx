'use client';

import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { Star } from 'lucide-react';
import { toast } from 'sonner';
import { StarRatingDisplay, StarRatingInput } from '@/components/shared/star-rating';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { useRateHistoryOutfit } from '@/lib/hooks/use-history';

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
function RatingForm({ outfitId, rating, onBusyChange, onDone }: {
  outfitId: string;
  rating: number | null;
  onBusyChange: (busy: boolean) => void;
  onDone: () => void;
}) {
  const t = useTranslations('outfits.cards');
  const rate = useRateHistoryOutfit(outfitId);

  async function save(nextRating: number | null) {
    onBusyChange(true);
    try {
      await rate.mutateAsync(nextRating);
      onDone();
    } catch {
      toast.error(t('ratingError'));
    } finally {
      onBusyChange(false);
    }
  }

  return <fieldset disabled={rate.isPending} className="space-y-3">
    <StarRatingInput value={rating ?? 0} onChange={save} />
    {rating !== null && <Button type="button" variant="ghost" onClick={() => save(null)}>{t('clearRating')}</Button>}
  </fieldset>;
}
