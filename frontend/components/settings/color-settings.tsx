'use client';

import { useState } from 'react';
import { Check } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { ColorSeasonDialog } from '@/components/color-season-dialog';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import type { PreferenceFields } from '@/lib/hooks/use-preference-fields';
import { useClothingColors } from '@/lib/hooks/use-translated-constants';
import type { Preferences } from '@/lib/types';

function ColorPicker({
  selected,
  onChange,
  label,
}: {
  selected: string[];
  onChange: (colors: string[]) => void;
  label: string;
}) {
  const clothingColors = useClothingColors();

  const toggleColor = (color: string) => {
    if (selected.includes(color)) {
      onChange(selected.filter((c) => c !== color));
    } else {
      onChange([...selected, color]);
    }
  };

  return (
    <div className="space-y-2">
      <Label>{label}</Label>
      <div className="flex flex-wrap gap-2">
        {clothingColors.map((color) => {
          const isSelected = selected.includes(color.value);
          return (
            <button
              key={color.value}
              type="button"
              onClick={() => toggleColor(color.value)}
              className={`w-8 h-8 rounded-full border-2 transition-all ${
                isSelected
                  ? 'border-primary ring-2 ring-primary/30 scale-110'
                  : 'border-muted-foreground/20 hover:border-muted-foreground/40'
              }`}
              style={{ backgroundColor: color.hex }}
              title={color.name}
            >
              {isSelected && (
                <Check
                  className={`h-4 w-4 mx-auto ${
                    color.value === 'white' || color.value === 'yellow' || color.value === 'beige'
                      ? 'text-photo-ink'
                      : 'text-photo-paper'
                  }`}
                />
              )}
            </button>
          );
        })}
      </div>
      {selected.length > 0 && (
        <div className="flex flex-wrap gap-1 mt-2">
          {selected.map((color) => {
            const colorInfo = clothingColors.find((c) => c.value === color);
            return (
              <Badge key={color} variant="secondary" className="gap-1">
                <div
                  className="w-2 h-2 rounded-full"
                  style={{ backgroundColor: colorInfo?.hex }}
                />
                {colorInfo?.name}
              </Badge>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function ColorSettings({ preferences }: { preferences: PreferenceFields }) {
  const t = useTranslations('settings');
  const { values: formData, updateField, commit } = preferences;
  const [paletteSeason, setPaletteSeason] = useState<NonNullable<Preferences['color_season']> | null>(null);

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('colors.favoriteColors')}</CardTitle>
        <CardDescription>
          {t('colors.description')}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        <ColorPicker
          label={t('colors.favoriteColors')}
          selected={formData.color_favorites || []}
          onChange={(colors) => updateField('color_favorites', colors)}
        />
        <ColorPicker
          label={t('colors.colorsToAvoid')}
          selected={formData.color_avoid || []}
          onChange={(colors) => updateField('color_avoid', colors)}
        />
        <div className="space-y-2">
          <Label htmlFor="color-season">{t('colorSeason.label')}</Label>
          <select
            id="color-season"
            className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
            value={formData.color_season || ''}
            onChange={(event) => {
              const season = event.target.value as Preferences['color_season'] || null;
              updateField('color_season', season);
              setPaletteSeason(season);
            }}
          >
            <option value="">{t('colorSeason.notSet')}</option>
            {([
              'deep-winter', 'cool-winter', 'clear-winter',
              'deep-autumn', 'warm-autumn', 'soft-autumn',
              'light-spring', 'warm-spring', 'clear-spring',
              'light-summer', 'cool-summer', 'soft-summer',
            ] as const).map((season) => (
              <option key={season} value={season}>{t(`colorSeason.${season}`)}</option>
            ))}
          </select>
          {paletteSeason && (
            <ColorSeasonDialog
              key={paletteSeason}
              season={paletteSeason}
              replacesColors={!!(formData.color_favorites?.length || formData.color_avoid?.length)}
              onClose={() => setPaletteSeason(null)}
              onApply={(palette) => {
                void commit({ color_favorites: palette.best, color_avoid: palette.avoid }, { atomic: true });
                setPaletteSeason(null);
              }}
            />
          )}
          <a className="block text-sm text-muted-foreground underline" href="https://colorwise.me/" target="_blank" rel="noopener noreferrer">
            {t('colorSeason.help')}
          </a>
        </div>
      </CardContent>
    </Card>
  );
}
