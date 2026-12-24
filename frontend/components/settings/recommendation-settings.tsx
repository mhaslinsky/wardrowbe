'use client';

import { useTranslations } from 'next-intl';
import { ChoiceRow } from '@/components/settings/choice-row';
import { FIELD, SettingsPart, SettingsRow, SWITCH } from '@/components/settings/rows';
import { Input } from '@/components/ui/input';
import { Switch } from '@/components/ui/switch';
import { PREFERENCE_DEFAULTS } from '@/lib/generated/preference-defaults';
import { AVOID_REPEAT_DAYS } from '@/lib/generated/scales';
import type { PreferenceFields } from '@/lib/hooks/use-preference-fields';
import { useOccasionOptions } from '@/lib/hooks/use-translated-constants';
import type { Preferences } from '@/lib/types';
import { cn } from '@/lib/utils';

export function RecommendationSettings({ preferences }: { preferences: PreferenceFields }) {
  const t = useTranslations('settings');
  const { saved, values, updateField, saveStagedField } = preferences;
  const occasions = useOccasionOptions([values.default_occasion, saved?.default_occasion]);

  return (
    <SettingsPart title={t('recommendations.title')}>
      <ChoiceRow
        label={t('recommendations.defaultOccasion')}
        value={values.default_occasion || PREFERENCE_DEFAULTS.default_occasion}
        options={occasions}
        onChange={(value) => updateField('default_occasion', value)}
      />
      <ChoiceRow
        wide
        label={t('recommendations.optionsPerDay')}
        value={values.options_per_day == null ? 'default' : String(values.options_per_day)}
        options={[
          { value: 'default', label: t('recommendations.optionsPerDayDefault') },
          ...['1', '2', '3', '4', '5'].map((count) => ({ value: count, label: count })),
        ]}
        onChange={(value) => updateField('options_per_day', value === 'default' ? null : Number(value))}
      />
      <ChoiceRow
        label={t('recommendations.varietyLevel')}
        value={values.variety_level || PREFERENCE_DEFAULTS.variety_level}
        options={(['low', 'moderate', 'high'] as const).map((value) => ({ value, label: t(`recommendations.varietyOptions.${value}`) }))}
        onChange={(value) => updateField('variety_level', value as Preferences['variety_level'])}
      />
      <SettingsRow label={t('recommendations.avoidRepeatDays')} htmlFor="avoid-repeat-days">
        <Input
          id="avoid-repeat-days"
          type="number"
          className={cn(FIELD, 'w-20')}
          value={values.avoid_repeat_days ?? AVOID_REPEAT_DAYS.default}
          onChange={(event) => updateField('avoid_repeat_days', event.target.value === '' ? AVOID_REPEAT_DAYS.default : parseInt(event.target.value), false)}
          onBlur={() => saveStagedField('avoid_repeat_days')}
          min={AVOID_REPEAT_DAYS.min}
          max={AVOID_REPEAT_DAYS.max}
        />
      </SettingsRow>
      <SettingsRow label={t('recommendations.preferUnderused')} htmlFor="prefer-underused">
        <Switch
          id="prefer-underused"
          className={SWITCH}
          checked={values.prefer_underused_items ?? PREFERENCE_DEFAULTS.prefer_underused_items}
          onCheckedChange={(checked) => updateField('prefer_underused_items', checked)}
        />
      </SettingsRow>
      <SettingsRow label={t('recommendations.suggestUnderwear')} htmlFor="suggest-underwear">
        <Switch
          id="suggest-underwear"
          className={SWITCH}
          checked={values.suggest_underwear ?? false}
          onCheckedChange={(checked) => updateField('suggest_underwear', checked)}
        />
      </SettingsRow>
    </SettingsPart>
  );
}
