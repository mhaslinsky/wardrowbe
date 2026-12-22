'use client';

import Link from 'next/link';
import { ArrowRight, BookmarkCheck } from 'lucide-react';

import { Card, CardContent } from '@/components/ui/card';
import { useOutfit } from '@/lib/hooks/use-outfits';
import { useOccasionLabel } from '@/lib/hooks/use-translated-constants';
import { formatDate } from '@/lib/utils';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { useLocale, useTranslations } from 'next-intl';

interface LineageCardProps {
  outfit: Outfit;
}

export function LineageCard({ outfit }: LineageCardProps) {
  const t = useTranslations('outfits.lineage');
  const locale = useLocale();
  const occasionLabel = useOccasionLabel();
  // The old ID only says where to link; whether this is a replacement is the server's answer.
  const replacesId = outfit.is_replacement ? outfit.replaces_outfit_id : null;
  const clonedFromId = outfit.cloned_from_outfit_id;

  const { data: referenced } = useOutfit(replacesId ?? clonedFromId ?? undefined);

  if (!replacesId && !clonedFromId) return null;
  if (!referenced) return null;

  const isReplacement = !!replacesId;
  const day = referenced.feedback?.worn_at ?? referenced.scheduled_for;
  const Icon = isReplacement ? ArrowRight : BookmarkCheck;

  const label = isReplacement
    ? day
      ? t('replacesWithDate', {
          occasion: occasionLabel(referenced.occasion),
          date: formatDate(day, locale, { month: 'short', day: 'numeric' }),
        })
      : t('replaces', { occasion: occasionLabel(referenced.occasion) })
    : t('fromLookbook', { name: referenced.name || occasionLabel(referenced.occasion) });

  return (
    <Card className="border-muted bg-muted/30">
      <CardContent className="p-3">
        <Link
          href={`/dashboard/outfits/${referenced.id}`}
          className="flex items-center gap-2 text-sm text-muted-foreground hover:text-foreground transition-colors"
        >
          <Icon className="h-4 w-4 shrink-0" />
          <span className="truncate">{label}</span>
        </Link>
      </CardContent>
    </Card>
  );
}
