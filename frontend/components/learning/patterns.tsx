'use client';

import { useTranslations } from 'next-intl';
import { Swatch } from '@/components/look/numbers';
import { SettingsPart } from '@/components/settings/rows';
import type { OccasionPattern, WeatherPreference } from '@/lib/hooks/use-learning';
import { useColorLabel, useOccasionLabel } from '@/lib/hooks/use-translated-constants';
import { cn } from '@/lib/utils';

const WEATHER_TYPE_KEYS: Record<string, string> = {
  cold: 'weatherTypeCold',
  cool: 'weatherTypeCool',
  mild: 'weatherTypeMild',
  hot: 'weatherTypeHot',
};

/** What it is about, how often it went well, and a line below. */
function PatternRow({ name, raw, success, children }: {
  name: string;
  /** The name comes from the server as it is stored. */
  raw?: boolean;
  success: number;
  children?: React.ReactNode;
}) {
  const t = useTranslations('learning');
  return (
    <li className="flex min-h-14 items-center justify-between gap-4 border-b py-2">
      <div className="min-w-0">
        <h3 className={cn('break-words font-sans text-text', raw && 'capitalize')}>{name}</h3>
        {children && <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted-foreground">{children}</div>}
      </div>
      <span className="shrink-0 text-sm tabular-nums text-muted-foreground">{t('successRate', { percent: Math.round(success * 100) })}</span>
    </li>
  );
}

export function OccasionPatterns({ patterns }: { patterns: OccasionPattern[] }) {
  const t = useTranslations('learning');
  const occasionLabel = useOccasionLabel();
  const colorLabel = useColorLabel();
  return (
    <SettingsPart title={t('occasionPatterns.title')}>
      <ul>
        {patterns.map((pattern) => (
          <PatternRow key={pattern.occasion} name={occasionLabel(pattern.occasion)} success={pattern.success_rate}>
            {pattern.preferred_colors.length > 0 && (
              <>
                {t('preferredColors')}
                {pattern.preferred_colors.map((color) => <Swatch key={color} color={color} label={colorLabel(color)} />)}
              </>
            )}
          </PatternRow>
        ))}
      </ul>
    </SettingsPart>
  );
}

export function WeatherPreferences({ preferences }: { preferences: WeatherPreference[] }) {
  const t = useTranslations('learning');
  return (
    <SettingsPart title={t('weatherPreferences.title')}>
      <ul>
        {preferences.map(({ weather_type: weather, preferred_layers: pieces, success_rate: success }) => {
          const key = WEATHER_TYPE_KEYS[weather];
          return (
            <PatternRow key={weather} name={key ? t(key) : weather} raw={!key} success={success}>
              {pieces !== null && t('weatherPreferences.layers', { count: pieces.toFixed(1) })}
            </PatternRow>
          );
        })}
      </ul>
    </SettingsPart>
  );
}
