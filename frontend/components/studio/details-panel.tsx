'use client';

import { useState } from 'react';
import { AlertTriangle, Loader2, Sparkles } from 'lucide-react';
import { toast } from 'sonner';

import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { OccasionChips } from '@/components/shared/occasion-chips';
import { api, getErrorMessage } from '@/lib/api';
import { ITEM_ROLE } from '@/lib/studio/canonical-order';
import { mergeAiAssist } from '@/lib/studio/ai-assist-merge';
import { computeWarnings } from '@/lib/studio/warnings';
import type { StudioItem } from '@/lib/studio/editor-state';
import type { Outfit, OutfitItem } from '@/lib/hooks/use-outfits';
import { useTranslations } from 'next-intl';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';

interface DetailsPanelProps {
  items: StudioItem[];
  name: string;
  occasion: string | null;
  /** An edit cannot change the occasion, so it is not asked there. */
  hideOccasion?: boolean;
  nameRequired?: boolean;
  onNameChange: (name: string) => void;
  onOccasionChange: (occasion: string) => void;
  /** False when the outfit changed while the answer was on its way. */
  onAiMerge: (merged: StudioItem[], from: StudioItem[]) => boolean | void;
}

function toStudioItem(item: OutfitItem): StudioItem {
  return {
    id: item.id,
    type: item.type,
    name: item.name,
    thumbnail_url: item.thumbnail_url ?? null,
    image_url: item.image_url ?? null,
    primary_color: item.primary_color,
  };
}

export function DetailsPanel({
  items,
  name,
  occasion,
  hideOccasion,
  nameRequired,
  onNameChange,
  onOccasionChange,
  onAiMerge,
}: DetailsPanelProps) {
  const typeLabel = useTypeLabel();
  const t = useTranslations('outfits.details');
  const [aiLoading, setAiLoading] = useState(false);
  const warnings = computeWarnings(items, t);

  const handleAiAssist = async () => {
    const outfitItems = items.filter((item) => ITEM_ROLE[item.type.trim().toLowerCase()] !== 'underwear');
    if (outfitItems.length === 0 || !occasion) {
      toast.error(t('aiAssistError'));
      return;
    }
    setAiLoading(true);
    try {
      const result = await api.post<Outfit>('/outfits/suggest', {
        occasion,
        include_items: outfitItems.map((item) => item.id),
      });

      const aiStudioItems = result.items.map(toStudioItem);
      const { merged, skipped } = mergeAiAssist(items, aiStudioItems);

      if (onAiMerge(merged, items) === false) return;

      if (skipped.length > 0) {
        for (const { item, reason } of skipped) {
          toast.info(
            t('skippedItem', { name: item.name || typeLabel(item.type), reason })
          );
        }
      } else if (merged.length > items.length) {
        toast.success(
          t('addedItems', { count: merged.length - items.length })
        );
      } else {
        toast.info(t('aiNoSuggestions'));
      }
    } catch (error) {
      toast.error(getErrorMessage(error, t('aiFailed')));
    } finally {
      setAiLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <Label htmlFor="studio-name" className="flex items-center gap-1">
          {t('name')}
          {nameRequired && (
            <span className="text-xs text-muted-foreground font-normal ml-1">
              {t('nameRequired')}
            </span>
          )}
        </Label>
        <Input
          id="studio-name"
          value={name}
          onChange={(e) => onNameChange(e.target.value)}
          placeholder={t('namePlaceholder')}
          maxLength={100}
        />
      </div>

      <div className="space-y-2" hidden={hideOccasion}>
        <Label className="flex items-center gap-1">
          {t('occasion')}
          <span className="text-destructive" aria-label={t('required')}>*</span>
        </Label>
        <OccasionChips selected={occasion} onSelect={onOccasionChange} />
        {!occasion && (
          <p className="text-xs text-muted-foreground mt-1">
            {t('pickOccasion')}
          </p>
        )}
      </div>

      {warnings.length > 0 && (
        <Alert>
          <AlertTriangle className="h-4 w-4 text-highlight" />
          <AlertDescription>
            <ul className="list-disc pl-4 space-y-1">
              {warnings.map((w) => (
                <li key={w} className="text-xs">
                  {w}
                </li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}

      <Button
        type="button"
        variant="outline"
        className="w-full"
        disabled={items.length === 0 || !occasion || aiLoading}
        onClick={handleAiAssist}
      >
        {aiLoading ? (
          <>
            <Loader2 className="h-4 w-4 mr-2 animate-spin" />
            {t('aiThinking')}
          </>
        ) : (
          <>
            <Sparkles className="h-4 w-4 mr-2" />
            {t('letAiFinish')}
          </>
        )}
      </Button>
    </div>
  );
}
