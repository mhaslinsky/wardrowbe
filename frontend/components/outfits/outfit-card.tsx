'use client';

import Link from 'next/link';
import Image from 'next/image';
import { garmentImageUrl } from '@/lib/garment-image';
import {
  BookmarkCheck,
  Bot,
  Layers,
  RefreshCw,
  Shirt,
  Sparkles,
} from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { Card, CardContent } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import { OutfitCardRating } from '@/components/outfits/outfit-card-rating';
import type { FeedbackTarget } from '@/components/feedback-dialog';
import { cn, formatRelativeDate } from '@/lib/utils';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import { useUserToday } from '@/lib/hooks/use-user';
import { useOccasionLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { useLocale, useTranslations, type createTranslator } from 'next-intl';
import type outfitsMessages from '@/messages/en/outfits.json';

type OutfitCardData = FeedbackTarget & Pick<
  Outfit,
  'name' | 'occasion' | 'scheduled_for' | 'reasoning' | 'highlights' | 'card_image_url' |
  'unowned_item_ids' | 'wear_count' | 'hidden_member_ids'
> & Partial<Pick<Outfit, 'cloned_from_outfit_id' | 'replaces_outfit_id' | 'saved_at'>> & {
  source: Outfit['source'] | 'inspiration';
  is_replacement?: boolean;
  // Outfit records carry the outfit's own rating; legacy outfit payloads only echo it on feedback.
  rating?: number | null;
};

interface OutfitCardProps {
  outfit: OutfitCardData;
  hideWashWarnings?: boolean;
  onClick?: () => void;
  selectMode?: boolean;
  // Only surfaces that refetch after a rating save show Rate, so the card never shows a stale rating.
  showRating?: boolean;
  selected?: boolean;
  onSelect?: (id: string, checked: boolean) => void;
}

// Typed against the en catalog because the app does not register its messages with next-intl,
// so useTranslations alone accepts any string and a mistyped key would only show at render.
export type OutfitCardTranslator = ReturnType<
  typeof createTranslator<{ outfits: typeof outfitsMessages }, 'outfits.cards'>
>;

function getSourceBadge(outfit: OutfitCardData, t: OutfitCardTranslator): {
  label: string;
  icon: React.ReactNode;
  className: string;
} | null {
  if (outfit.unowned_item_ids?.length) return { label: t('unbought'), icon: <Shirt className="h-3 w-3" />, className: 'bg-amber-100 text-amber-700 border-amber-200' };
  if (outfit.is_replacement || outfit.replaces_outfit_id) {
    return {
      label: t('replacement'),
      icon: <RefreshCw className="h-3 w-3" />,
      className: 'bg-orange-100 text-orange-700 border-orange-200',
    };
  }
  if (
    outfit.cloned_from_outfit_id &&
    outfit.source === 'manual' &&
    outfit.scheduled_for
  ) {
    return {
      label: t('worn'),
      icon: <BookmarkCheck className="h-3 w-3" />,
      className: 'bg-emerald-100 text-emerald-700 border-emerald-200',
    };
  }
  if (outfit.source === 'manual') {
    return {
      label: t('studio'),
      icon: <Shirt className="h-3 w-3" />,
      className: 'bg-purple-100 text-purple-700 border-purple-200',
    };
  }
  if (outfit.source === 'pairing') {
    return {
      label: t('pairing'),
      icon: <Layers className="h-3 w-3" />,
      className: 'bg-amber-100 text-amber-700 border-amber-200',
    };
  }
  if (outfit.source === 'external' || outfit.source === 'inspiration') {
    return {
      label: t('external'),
      icon: <Bot className="h-3 w-3" />,
      className: 'bg-teal-100 text-teal-700 border-teal-200',
    };
  }
  return {
    label: t('ai'),
    icon: <Sparkles className="h-3 w-3" />,
    className: 'bg-blue-100 text-blue-700 border-blue-200',
  };
}

function getMetaLabel(outfit: OutfitCardData, t: OutfitCardTranslator, locale: string, today: string): string | null {
  if (!outfit.scheduled_for) return outfit.saved_at ? t('lookbookTemplate') : null;
  try {
    return formatRelativeDate(outfit.scheduled_for, locale, today);
  } catch {
    return outfit.scheduled_for;
  }
}

export function OutfitCard({ outfit, onClick, selectMode, showRating, selected, onSelect, hideWashWarnings = false }: OutfitCardProps) {
  const typeLabel = useTypeLabel();
  const t: OutfitCardTranslator = useTranslations('outfits.cards');
  const locale = useLocale();
  const getUserToday = useUserToday();
  const occasionLabel = useOccasionLabel();
  const getTitle = useOutfitTitle();
  const badge = getSourceBadge(outfit, t);
  const visibleItems = outfit.items.slice(0, outfit.items.length > 8 ? 7 : 8);
  const dirtyCount = outfit.items.filter(item => item.needs_wash).length;
  const overflow = outfit.items.length - visibleItems.length;
  const cellCount = Math.max(Math.min(outfit.items.length, 8), 1);
  const besidePicture = Boolean(outfit.card_image_url);
  // Beside a picture the tiles stay square and top-aligned; past six pieces, four rows of two
  // would overflow the 5:4 area, so they go three across.
  const gridColumns = Math.min(cellCount, besidePicture ? (cellCount > 6 ? 3 : 2) : 4);
  const gridRows = Math.ceil(cellCount / gridColumns);
  const tileClass = cn('relative rounded overflow-hidden bg-background', besidePicture && 'aspect-square');
  // Three-across tiles on a narrow card are too small for the word, so the badge becomes a dot.
  const compactWashMark = besidePicture && gridColumns > 2;

  const handleCheckboxClick = (event: React.MouseEvent) => {
    event.stopPropagation();
  };

  const handleCardClick = selectMode
    ? () => onSelect?.(outfit.id, !selected)
    : onClick;

  const content = (
    <Card
      className={cn(
        'overflow-hidden transition-all hover:shadow-md [container-type:inline-size]',
        handleCardClick && 'cursor-pointer',
        selectMode && selected && 'ring-2 ring-primary shadow-md'
      )}
      onClick={handleCardClick}
    >
      <CardContent className="p-0">
        <div data-layout={outfit.card_image_url ? 'picture-beside' : undefined} className="relative flex aspect-[5/4] bg-muted">
          <div className="relative min-w-0 flex-1">
            {selectMode && (
              <div
                className="absolute top-2 left-2 z-10"
                onClick={handleCheckboxClick}
              >
                <Checkbox
                  checked={!!selected}
                  onCheckedChange={(checked) => onSelect?.(outfit.id, checked === true)}
                  className="bg-background/80 backdrop-blur-sm"
                />
              </div>
            )}
            <div className={cn('absolute inset-0 grid gap-0.5 p-2', besidePicture && 'content-start')} style={{ gridTemplateColumns: `repeat(${gridColumns}, minmax(0, 1fr))`, gridTemplateRows: besidePicture ? undefined : gridRows > 1 ? `repeat(${gridRows}, minmax(0, 1fr))` : 'minmax(0, 1fr)' }}>
              {visibleItems.map((item, idx) => (
                <div
                  key={`${item.id}-${idx}`}
                  className={tileClass}
                >
                  {garmentImageUrl(item, 'card') ? (
                    <Image
                      src={garmentImageUrl(item, 'card')!}
                      alt={item.name || typeLabel(item.type)}
                      fill
                      className="object-contain"
                      sizes="(max-width: 640px) 25vw, 15vw"
                      loading="lazy"
                    />
                  ) : (
                    <div className="w-full h-full flex items-center justify-center">
                      <span className="text-[10px] text-muted-foreground">
                        {typeLabel(item.type)}
                      </span>
                    </div>
                  )}
                  {!hideWashWarnings && item.needs_wash && compactWashMark && (
                    <span role="img" aria-label={t('wash')} title={t('wash')} data-wash-mark="dot" className="absolute bottom-1 left-1 size-2 rounded-full bg-primary ring-1 ring-background" />
                  )}
                  {!hideWashWarnings && item.needs_wash && !compactWashMark && (
                    <Badge className="absolute bottom-1 left-1 whitespace-nowrap px-1 text-[10px]">
                      <span className="[@container(min-width:480px)]:hidden">{t('wash')}</span>
                      <span className="hidden [@container(min-width:480px)]:inline">{t('inTheWash')}</span>
                    </Badge>
                  )}
                </div>
              ))}
              {overflow > 0 && (
                <div className={cn(tileClass, 'flex items-center justify-center')}>
                  <span className="text-sm font-medium text-muted-foreground">
                    +{overflow}
                  </span>
                </div>
              )}
            </div>
          </div>
          {outfit.card_image_url && <div className="w-1/2 shrink-0 py-2 pr-2">
            <div className="relative h-full overflow-hidden rounded bg-background">
              <Image unoptimized src={outfit.card_image_url} alt={getTitle(outfit)} fill className="object-contain" sizes="(max-width: 640px) 50vw, 17vw" />
            </div>
          </div>}
        </div>
        <div className="p-3 space-y-1">
          {badge && (
            <div
              className={cn(
                'inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium',
                badge.className
              )}
            >
              {badge.icon}
              <span>{badge.label}</span>
            </div>
          )}
          {!hideWashWarnings && dirtyCount > 0 && <p className="text-xs text-amber-700">{t('piecesInWash', { count: dirtyCount })}</p>}
          {outfit.wear_count != null && outfit.wear_count > 0 && (
            <p className="text-xs text-muted-foreground">{t('wearCount', { count: outfit.wear_count })}</p>
          )}
          {(outfit.hidden_member_ids?.length ?? 0) > 0 && (
            <details onClick={(event) => event.stopPropagation()}>
              <summary className="text-xs cursor-pointer">{t('history')}</summary>
              {outfit.hidden_member_ids?.map((memberId, index) => (
                <Link key={memberId} href={`/dashboard/outfits/${memberId}`} className="block text-xs underline">
                  {t('record', { count: index + 1 })}
                </Link>
              ))}
            </details>
          )}
          <h3 className="text-sm font-semibold leading-tight truncate">
            {outfit.hidden_member_ids?.length ? (
              <Link href={`/dashboard/outfits/${outfit.id}`}>{getTitle(outfit)}</Link>
            ) : getTitle(outfit)}
          </h3>
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <Badge variant="outline" className="capitalize">
              {occasionLabel(outfit.occasion)}
            </Badge>
            <span>{getMetaLabel(outfit, t, locale, getUserToday())}</span>
          </div>
        </div>
      </CardContent>
    </Card>
  );

  const linkedContent = selectMode || onClick || outfit.hidden_member_ids?.length
    ? content
    : <Link href={`/dashboard/outfits/${outfit.id}`} className="block">{content}</Link>;
  if (selectMode || !showRating) return linkedContent;

  return <div className="space-y-2">
    {linkedContent}
    <OutfitCardRating key={outfit.id} outfitId={outfit.id} rating={outfit.rating !== undefined ? outfit.rating : outfit.feedback?.rating ?? null} />
  </div>;
}
