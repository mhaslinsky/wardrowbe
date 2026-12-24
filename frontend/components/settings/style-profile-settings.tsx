'use client';

import { useTranslations } from 'next-intl';
import { SettingsPart } from '@/components/settings/rows';
import { Slider } from '@/components/ui/slider';
import { STYLE_SCORE } from '@/lib/generated/scales';
import type { PreferenceFields } from '@/lib/hooks/use-preference-fields';
import { DEFAULT_STYLE_PROFILE } from '@/lib/preferences';

const STYLES = ['casual', 'formal', 'sporty', 'minimalist', 'bold'] as const;

export function StyleProfileSettings({ preferences }: { preferences: PreferenceFields }) {
  const t = useTranslations('settings');
  const tConst = useTranslations('constants');
  const { values, updateStyleProfile } = preferences;

  return (
    <SettingsPart title={t('styleProfile.title')}>
      {STYLES.map((style) => {
        const value = values.style_profile?.[style] ?? DEFAULT_STYLE_PROFILE[style];
        return (
          <div key={style} className="grid min-h-14 grid-cols-[minmax(0,6.5rem)_minmax(0,1fr)_2.75rem] items-center gap-3 border-b">
            <span className="break-words text-text">{tConst(`styles.${style}`)}</span>
            <Slider
              aria-label={tConst(`styles.${style}`)}
              className="h-11"
              value={[value]}
              onValueChange={(next) => updateStyleProfile(style, next[0])}
              onValueCommit={(next) => updateStyleProfile(style, next[0], true)}
              min={STYLE_SCORE.min}
              max={STYLE_SCORE.max}
              step={10}
            />
            <span className="text-right text-sm tabular-nums text-muted-foreground">{value}%</span>
          </div>
        );
      })}
    </SettingsPart>
  );
}
