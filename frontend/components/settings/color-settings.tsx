'use client';

import { useId, useState } from 'react';
import { useTranslations } from 'next-intl';
import { ColorSeasonDialog } from '@/components/color-season-dialog';
import { ColorChart } from '@/components/look/color-chart';
import { AvoidScopes } from '@/components/settings/avoid-scopes';
import { HEADING } from '@/components/settings/rows';
import type { PreferenceFields } from '@/lib/hooks/use-preference-fields';
import type { Preferences } from '@/lib/types';

const SEASONS = [
  'deep-winter', 'cool-winter', 'clear-winter',
  'deep-autumn', 'warm-autumn', 'soft-autumn',
  'light-spring', 'warm-spring', 'clear-spring',
  'light-summer', 'cool-summer', 'soft-summer',
] as const;

export function ColorSettings({ preferences }: { preferences: PreferenceFields }) {
  const t = useTranslations('settings');
  const headings = useId();
  const { values, updateField, commit } = preferences;
  const [paletteSeason, setPaletteSeason] = useState<NonNullable<Preferences['color_season']> | null>(null);

  return (
    <>
      {([['color_favorites', 'colors.favoriteColors'], ['color_avoid', 'colors.colorsToAvoid']] as const).map(([field, label]) => {
        const chosen = values[field] || [];
        return (
          <section key={field} className="-mx-4 sm:mx-0">
            <h2 id={`${headings}-${field}`} className={`${HEADING} px-4 pb-2 sm:px-0`}>{t(label)}</h2>
            <ColorChart
              labelledBy={`${headings}-${field}`}
              selected={chosen}
              onToggle={(color) => updateField(field, chosen.includes(color) ? chosen.filter((one) => one !== color) : [...chosen, color])}
            />
            {field === 'color_avoid' && (
              <AvoidScopes
                labelledBy={`${headings}-${field}`}
                colors={chosen}
                scopes={values.color_avoid_scopes}
                onChange={(scopes) => updateField('color_avoid_scopes', scopes)}
              />
            )}
          </section>
        );
      })}
      <section>
        <h2 className="pb-1"><label htmlFor="color-season" className={HEADING}>{t('colorSeason.label')}</label></h2>
        <select
          id="color-season"
          className="h-12 w-full border-y bg-background text-text"
          value={values.color_season || ''}
          onChange={(event) => {
            const season = event.target.value as Preferences['color_season'] || null;
            updateField('color_season', season);
            setPaletteSeason(season);
          }}
        >
          <option value="">{t('colorSeason.notSet')}</option>
          {SEASONS.map((season) => <option key={season} value={season}>{t(`colorSeason.${season}`)}</option>)}
        </select>
        {paletteSeason && (
          <ColorSeasonDialog
            key={paletteSeason}
            season={paletteSeason}
            replacesColors={!!(values.color_favorites?.length || values.color_avoid?.length)}
            onClose={() => setPaletteSeason(null)}
            onApply={(palette) => {
              void commit({ color_favorites: palette.best, color_avoid: palette.avoid }, { atomic: true });
              setPaletteSeason(null);
            }}
          />
        )}
        <a className="inline-flex min-h-11 items-center text-sm text-muted-foreground underline" href="https://colorwise.me/" target="_blank" rel="noopener noreferrer">
          {t('colorSeason.help')}
        </a>
      </section>
    </>
  );
}
