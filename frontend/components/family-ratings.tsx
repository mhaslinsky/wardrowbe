'use client';

import { useState } from 'react';
import { Loader2, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar';
import { toast } from 'sonner';
import { useRateFamilyOutfit, useRemoveFamilyRating } from '@/lib/hooks/use-family';
import { FamilyRating } from '@/lib/types';
import { useTranslations } from 'next-intl';
import { StarRatingDisplay, StarRatingInput } from '@/components/shared/star-rating';

interface FamilyRatingFormProps {
  outfitId: string;
  existingRating?: FamilyRating;
  onSuccess?: () => void;
}

export function FamilyRatingForm({ outfitId, existingRating, onSuccess }: FamilyRatingFormProps) {
  const t = useTranslations('family.ratings');
  const [rating, setRating] = useState(existingRating?.rating ?? 0);
  const [comment, setComment] = useState(existingRating?.comment ?? '');
  const submitRating = useRateFamilyOutfit();

  const handleSubmit = async () => {
    if (rating === 0) {
      toast.error(t('selectRating'));
      return;
    }
    try {
      await submitRating.mutateAsync({
        outfitId,
        rating,
        comment: comment.trim() || undefined,
      });
      toast.success(existingRating ? t('ratingUpdated') : t('ratingSubmitted'));
      onSuccess?.();
    } catch {
      toast.error(t('submitError'));
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        <span className="text-sm font-medium">{t('yourRating')}</span>
        <StarRatingInput value={rating} onChange={setRating} />
      </div>
      <Textarea
        placeholder={t('addComment')}
        value={comment}
        onChange={(e) => setComment(e.target.value)}
        rows={2}
        maxLength={500}
        className="resize-none text-sm"
      />
      <Button
        size="sm"
        onClick={handleSubmit}
        disabled={rating === 0 || submitRating.isPending}
      >
        {submitRating.isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
        {existingRating ? t('updateRating') : t('submitRating')}
      </Button>
    </div>
  );
}

function getInitials(name: string) {
  return name
    .split(' ')
    .map((word) => word[0])
    .join('')
    .toUpperCase()
    .slice(0, 2);
}

interface FamilyRatingsDisplayProps {
  ratings: FamilyRating[];
  outfitId: string;
  currentUserId?: string;
  onRemoved?: () => void;
}

export function FamilyRatingsDisplay({
  ratings,
  outfitId,
  currentUserId,
  onRemoved,
}: FamilyRatingsDisplayProps) {
  const t = useTranslations('family.ratings');
  const removeRating = useRemoveFamilyRating();

  if (ratings.length === 0) return null;

  const handleRemove = async () => {
    try {
      await removeRating.mutateAsync(outfitId);
      toast.success(t('ratingRemoved'));
      onRemoved?.();
    } catch {
      toast.error(t('removeError'));
    }
  };

  return (
    <div className="space-y-3">
      {ratings.map((rating) => (
        <div
          key={rating.id}
          data-testid="family-rating"
          className="flex items-start gap-3 p-2 rounded-lg bg-muted/50"
        >
          <Avatar className="h-8 w-8">
            <AvatarImage src={rating.user_avatar_url ?? undefined} />
            <AvatarFallback className="text-xs">
              {getInitials(rating.user_display_name)}
            </AvatarFallback>
          </Avatar>
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2">
              <span className="text-sm font-medium truncate">{rating.user_display_name}</span>
              <StarRatingDisplay value={rating.rating} />
            </div>
            {rating.comment && (
              <p className="text-xs text-muted-foreground mt-0.5">&ldquo;{rating.comment}&rdquo;</p>
            )}
          </div>
          {currentUserId && rating.user_id === currentUserId && (
            <Button
              variant="ghost"
              size="icon"
              aria-label={t('removeRating')}
              className="h-7 w-7 text-muted-foreground hover:text-destructive"
              onClick={handleRemove}
              disabled={removeRating.isPending}
            >
              {removeRating.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Trash2 className="h-3.5 w-3.5" />
              )}
            </Button>
          )}
        </div>
      ))}
    </div>
  );
}
