'use client';

import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { Swatch } from '@/components/look/numbers';
import { SettingsPart, WORD_BUTTON } from '@/components/settings/rows';
import type { PreferenceSuggestions } from '@/lib/hooks/use-learning';
import { useColorLabel } from '@/lib/hooks/use-translated-constants';
import { cn } from '@/lib/utils';

export function SuggestedUpdates({ suggestions }: { suggestions: NonNullable<PreferenceSuggestions['suggestions']> }) {
  const t = useTranslations('learning');
  const colorLabel = useColorLabel();
  const rows = [
    { label: t('suggestedUpdates.addToFavorites'), colors: suggestions.suggested_favorite_colors },
    { label: t('suggestedUpdates.addToAvoid'), colors: suggestions.suggested_avoid_colors },
  ];
  return (
    <SettingsPart title={t('suggestedUpdates.title')}>
      {rows.map(({ label, colors }) => colors && (
        <div key={label} className="space-y-2 border-b py-3">
          <p className="text-sm text-muted-foreground">{label}</p>
          <ul aria-label={label} className="flex flex-wrap gap-x-4 gap-y-2">
            {colors.map((color) => (
              <li key={color} className="flex min-w-0 items-center gap-2 text-text"><Swatch color={color} />{colorLabel(color)}</li>
            ))}
          </ul>
        </div>
      ))}
      <Link href="/dashboard/settings/colors" className={cn(WORD_BUTTON, 'mt-1 w-fit')}>{t('suggestedUpdates.updatePreferences')}</Link>
    </SettingsPart>
  );
}
