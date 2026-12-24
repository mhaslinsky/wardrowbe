'use client';

import Link from 'next/link';
import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { DayPicture } from '@/components/look/month/day-picture';
import { TILE_GAP } from '@/components/look/list-grid';
import { PieceCaption } from '@/components/look/piece-caption';
import { clothesClass } from '@/components/look/tile';
import { OutfitCardRating } from '@/components/outfits/outfit-card-rating';
import { SwapPicker } from '@/components/swap-picker';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { garmentImageUrl } from '@/lib/garment-image';
import { useOutfitRecord } from '@/lib/hooks/use-outfit-record';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import { useSaveOutfit, type Outfit } from '@/lib/hooks/use-outfits';
import { usePreferences } from '@/lib/hooks/use-preferences';
import { useRoleLabel, useTypeLabel, useWeatherConditionLabel } from '@/lib/hooks/use-translated-constants';
import { displayValue, formatTemp } from '@/lib/temperature';
import { cn } from '@/lib/utils';

export interface DayLook {
  key: string;
  outfit: Outfit;
  rating: number | null;
  suggestionId?: string;
  planned?: boolean;
  /** A past wear is logged again with the pieces it had, not the outfit's current ones. */
  itemIds?: string[];
  /** The day of that wear. */
  wornOn?: string;
}

// The AI's short names for the layers.
const LAYER_ROLES: Record<string, string> = { base: 'base_top', mid: 'mid_layer', outer: 'outer_layer' };

export type Dismissal = 'not-today' | 'never';

/** One outfit up close, with everything that can be done with it on the day. */
export function LookSheet({ look, basePieceId, disabled, onSwap, onDismiss, onClose, onCloseAutoFocus }: {
  look: DayLook;
  basePieceId?: string;
  disabled: boolean;
  /** Left out for a day that cannot be logged yet. */
  onSwap?: (itemIds: string[]) => void;
  onDismiss: (action: Dismissal) => void;
  onClose: () => void;
  onCloseAutoFocus: (event: Event) => void;
}) {
  const t = useTranslations('suggest');
  const day = useTranslations('outfits.day');
  const cards = useTranslations('outfits.cards');
  const common = useTranslations('common');
  const typeLabel = useTypeLabel();
  const roleLabel = useRoleLabel();
  const conditionLabel = useWeatherConditionLabel();
  const { data: preferences } = usePreferences();
  const unit = preferences?.temperature_unit === 'fahrenheit' ? 'fahrenheit' : 'celsius';
  // The sheet stays open after a rating, so it reads the saved one again.
  const { data: record } = useOutfitRecord(look.outfit.id);
  const save = useSaveOutfit();
  const [swapping, setSwapping] = useState(false);
  const { outfit, suggestionId } = look;
  const { weather } = outfit;
  const saved = save.isSuccess || !!outfit.saved_at;
  const title = useOutfitTitle()(outfit);

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent aria-describedby={undefined} onCloseAutoFocus={onCloseAutoFocus} className="max-h-[90dvh] grid-cols-[minmax(0,1fr)] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="break-words px-6 leading-6 sm:px-0 sm:pr-6">{title}</DialogTitle>
        </DialogHeader>
        {swapping ? (
          <SwapPicker outfit={outfit} onConfirm={(ids) => { if (!disabled) onSwap?.(ids); }} />
        ) : (
          <>
            <DayPicture outfit={outfit} fit="contain" className="h-64 w-full" />
            <div className="flex flex-wrap gap-2 [&_button]:min-h-11">
              {onSwap && <Button variant="outline" disabled={disabled || !outfit.items.length} onClick={() => setSwapping(true)}>{day('swap')}</Button>}
              <OutfitCardRating outfitId={outfit.id} rating={record ? record.rating : look.rating} />
              {suggestionId && (
                <>
                  <Button variant="outline" disabled={save.isPending || saved} onClick={() => save.mutate(outfit.id)}>{saved ? t('saved') : common('save')}</Button>
                  <Button variant="outline" disabled={disabled} onClick={() => onDismiss('not-today')}>{day('notToday')}</Button>
                  <Button variant="ghost" className="text-muted-foreground" disabled={disabled} onClick={() => onDismiss('never')}>{day('never')}</Button>
                </>
              )}
            </div>
            {save.isError && <p role="alert" className="text-danger">{t('saveFailed')}</p>}
            {weather && (
              <p className="text-muted-foreground">
                {`${formatTemp(weather.temperature, unit)} ${t('weather.feelsLikeInline', { temp: displayValue(weather.feels_like, unit) })} · ${conditionLabel(weather.condition)} · ${t('weather.rainChance', { chance: weather.precipitation_chance })}`}
              </p>
            )}
            {outfit.reasoning && <p>{outfit.reasoning}</p>}
            {!!outfit.highlights?.length && (
              <ul className="list-disc space-y-1 pl-5">{outfit.highlights.map((highlight) => <li key={highlight}>{highlight}</li>)}</ul>
            )}
            {outfit.style_notes && <p><span className="font-semibold">{t('tip')}</span> {outfit.style_notes}</p>}
            <ul className={cn('grid grid-cols-3 gap-y-3', TILE_GAP)}>
              {outfit.items.map((item) => {
                const picture = garmentImageUrl(item, 'card');
                return (
                  <li key={item.id} className="min-w-0">
                    <Link href={`/dashboard/wardrobe?item=${item.id}`} className="block min-h-11">
                      <span className="block h-28 bg-plate p-2">
                        {picture && (
                          // eslint-disable-next-line @next/next/no-img-element
                          <img src={picture} alt="" className={cn(clothesClass(picture), 'h-full w-full object-contain')} />
                        )}
                      </span>
                      <PieceCaption className="px-1 pt-1" name={item.name || typeLabel(item.type)} brand={item.id === basePieceId ? t('baseItem.basePiece') : item.needs_wash ? cards('wash') : null} />
                      {item.layer_type && <p className="px-1 text-label font-normal tracking-normal text-muted-foreground">{roleLabel(LAYER_ROLES[item.layer_type] ?? item.layer_type)}</p>}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
