'use client';

import { useTranslations } from 'next-intl';
import { ChoiceRow } from '@/components/settings/choice-row';
import { FIELD, SettingsPart, SettingsRow } from '@/components/settings/rows';
import { Input } from '@/components/ui/input';
import { PREFERENCE_DEFAULTS } from '@/lib/generated/preference-defaults';
import { TEMPERATURE_THRESHOLDS_CELSIUS } from '@/lib/generated/scales';
import type { PreferenceFields } from '@/lib/hooks/use-preference-fields';
import { tempSymbol, toCelsius, toF } from '@/lib/temperature';
import type { Preferences } from '@/lib/types';
import { cn } from '@/lib/utils';

const HOURS = Array.from({ length: 24 }, (_, hour) => ({ value: String(hour), label: `${String(hour).padStart(2, '0')}:00` }));

/** Active hours, temperature and layering. */
export function WeatherSettings({ preferences }: { preferences: PreferenceFields }) {
  const t = useTranslations('settings');
  const { values, updateField, saveStagedField, activeStart, activeEnd, activeHoursInvalid, updateActiveHours } = preferences;
  const unit = values.temperature_unit || PREFERENCE_DEFAULTS.temperature_unit;
  const isFahrenheit = unit === 'fahrenheit';
  const display = (celsius: number) => (isFahrenheit ? Math.round(toF(celsius)) : celsius);

  return (
    <>
      <SettingsPart title={t('activeHours.title')} hint={t('activeHours.description')}>
        {([['start', 'active_start_hour', activeStart], ['end', 'active_end_hour', activeEnd]] as const).map(([boundary, field, hour]) => (
          <ChoiceRow
            key={field}
            label={t(`activeHours.${boundary}`)}
            value={String(hour)}
            options={HOURS}
            onChange={(value) => updateActiveHours(field, Number(value))}
            invalid={activeHoursInvalid}
            describedBy={activeHoursInvalid ? 'active-hours-error' : undefined}
          />
        ))}
        {activeHoursInvalid && <p id="active-hours-error" role="alert" className="pt-2 text-sm text-destructive">{t('activeHours.invalid')}</p>}
      </SettingsPart>

      <SettingsPart title={t('temperature.title')}>
        <ChoiceRow
          label={t('temperature.unit')}
          value={unit}
          options={(['celsius', 'fahrenheit'] as const).map((value) => ({ value, label: t(`temperature.${value}`) }))}
          onChange={(value) => updateField('temperature_unit', value as Preferences['temperature_unit'])}
        />
        <ChoiceRow
          label={t('temperature.sensitivity')}
          value={values.temperature_sensitivity || PREFERENCE_DEFAULTS.temperature_sensitivity}
          options={(['low', 'normal', 'high'] as const).map((value) => ({ value, label: t(`temperature.sensitivityOptions.${value}`) }))}
          onChange={(value) => updateField('temperature_sensitivity', value as Preferences['temperature_sensitivity'])}
        />
        <ChoiceRow
          label={t('temperature.layering')}
          value={values.layering_preference || PREFERENCE_DEFAULTS.layering_preference}
          options={(['minimal', 'moderate', 'heavy'] as const).map((value) => ({ value, label: t(`temperature.layeringOptions.${value}`) }))}
          onChange={(value) => updateField('layering_preference', value as Preferences['layering_preference'])}
        />
        {([['cold_threshold', 'coldThreshold', TEMPERATURE_THRESHOLDS_CELSIUS.cold], ['hot_threshold', 'hotThreshold', TEMPERATURE_THRESHOLDS_CELSIUS.hot]] as const).map(([field, label, range]) => (
          <SettingsRow key={field} label={t(`temperature.${label}`, { unit: tempSymbol(unit) })} htmlFor={field}>
            <Input
              id={field}
              type="number"
              className={cn(FIELD, 'w-20')}
              value={display(values[field] ?? range.default)}
              onBlur={() => saveStagedField(field)}
              onChange={(event) => {
                const raw = event.target.value === '' ? display(range.default) : parseInt(event.target.value);
                updateField(field, isFahrenheit ? Math.round(toCelsius(raw)) : raw, false);
              }}
              min={display(range.min)}
              max={display(range.max)}
            />
          </SettingsRow>
        ))}
      </SettingsPart>
    </>
  );
}
