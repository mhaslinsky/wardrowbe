'use client';

import { useTranslations } from 'next-intl';
import { FIELD, SettingsPart, SettingsRow, WORD_BUTTON } from '@/components/settings/rows';
import { Input } from '@/components/ui/input';
import type { ProfileFieldsState } from '@/lib/hooks/use-profile-fields';
import { BODY_MEASUREMENT_FIELDS } from '@/lib/measurements';
import { cn } from '@/lib/utils';

const SIZES = [['shirt_size', 'shirtSize'], ['pants_size', 'pantsSize'], ['dress_size', 'dressSize'], ['shoe_size', 'shoeSize']] as const;

export function BodyMeasurementSettings({ profile }: { profile: ProfileFieldsState }) {
  const t = useTranslations('settings');
  const tc = useTranslations('common');
  const { unitSystem, toggleUnits, changeMeasurement, saveMeasurements } = profile;
  const measurements = profile.values.body_measurements || {};
  const metric = unitSystem === 'metric';

  return (
    <>
      <SettingsPart title={t('body.title')} data-posthog-measurements>
        <SettingsRow label={t('body.unitSystem')}>
          <button type="button" className={WORD_BUTTON} onClick={toggleUnits}>{metric ? t('body.metric') : t('body.imperial')}</button>
        </SettingsRow>
        {BODY_MEASUREMENT_FIELDS.map((field) => (
          <SettingsRow key={field.key} label={t(`body.fields.${field.key}`)} htmlFor={`body-${field.key}`}>
            <span className="flex items-center gap-2">
              <Input
                id={`body-${field.key}`}
                type="number"
                step="0.1"
                min="0"
                className={cn(FIELD, 'w-28')}
                value={measurements[field.key] ?? ''}
                onChange={(event) => changeMeasurement(field.key, event.target.value)}
                onBlur={saveMeasurements}
                placeholder={tc('example', { value: metric ? field.exampleMetric : field.exampleImperial })}
              />
              <span className="w-7 text-sm text-muted-foreground">{metric ? field.unitMetric : field.unitImperial}</span>
            </span>
          </SettingsRow>
        ))}
      </SettingsPart>
      <SettingsPart title={t('body.sizesLabel')} data-posthog-measurements>
        {SIZES.map(([key, label]) => (
          <SettingsRow key={key} label={t(`body.sizeFields.${label}`)} htmlFor={`body-${key}`}>
            <Input
              id={`body-${key}`}
              className={cn(FIELD, 'w-44')}
              value={measurements[key] ?? ''}
              onChange={(event) => changeMeasurement(key, event.target.value)}
              onBlur={saveMeasurements}
              placeholder={t(`body.sizePlaceholders.${key}`)}
            />
          </SettingsRow>
        ))}
      </SettingsPart>
    </>
  );
}
