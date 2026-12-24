'use client';

import { useTranslations } from 'next-intl';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { PREFERENCE_DEFAULTS } from '@/lib/generated/preference-defaults';
import { TEMPERATURE_THRESHOLDS_CELSIUS } from '@/lib/generated/scales';
import type { PreferenceFields } from '@/lib/hooks/use-preference-fields';
import { toCelsius, toF } from '@/lib/temperature';

/** Active hours, temperature and layering. */
export function WeatherSettings({ preferences }: { preferences: PreferenceFields }) {
  const t = useTranslations('settings');
  const { values: formData, updateField, saveStagedField, activeStart, activeEnd, activeHoursInvalid, updateActiveHours } = preferences;

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('temperature.title')}</CardTitle>
        <CardDescription>
          {t('temperature.description')}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <fieldset className="space-y-2">
          <legend className="font-medium">{t('activeHours.title')}</legend>
          <p className="text-sm text-muted-foreground">{t('activeHours.description')}</p>
          <div className="grid gap-4 sm:grid-cols-2">
            {(['start', 'end'] as const).map((boundary) => (
              <div key={boundary} className="space-y-2">
                <Label htmlFor={`active-${boundary}`}>{t(`activeHours.${boundary}`)}</Label>
                <Select
                  value={String(boundary === 'start' ? activeStart : activeEnd)}
                  onValueChange={(value) => updateActiveHours(boundary === 'start' ? 'active_start_hour' : 'active_end_hour', Number(value))}
                >
                  <SelectTrigger id={`active-${boundary}`} aria-invalid={activeHoursInvalid} aria-describedby={activeHoursInvalid ? 'active-hours-error' : undefined}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {Array.from({ length: 24 }, (_, hour) => (
                      <SelectItem key={hour} value={String(hour)}>{`${String(hour).padStart(2, '0')}:00`}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            ))}
          </div>
          {activeHoursInvalid && <p id="active-hours-error" role="alert" className="text-sm text-destructive">{t('activeHours.invalid')}</p>}
        </fieldset>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label>{t('temperature.unit')}</Label>
            <Select
              value={formData.temperature_unit || PREFERENCE_DEFAULTS.temperature_unit}
              onValueChange={(v) =>
                updateField('temperature_unit', v as 'celsius' | 'fahrenheit')
              }
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="celsius">{t('temperature.celsius')}</SelectItem>
                <SelectItem value="fahrenheit">{t('temperature.fahrenheit')}</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-2">
            <Label>{t('temperature.sensitivity')}</Label>
            <Select
              value={formData.temperature_sensitivity || PREFERENCE_DEFAULTS.temperature_sensitivity}
              onValueChange={(v) =>
                updateField('temperature_sensitivity', v as 'low' | 'normal' | 'high')
              }
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="low">{t('temperature.sensitivityOptions.low')}</SelectItem>
                <SelectItem value="normal">{t('temperature.sensitivityOptions.normal')}</SelectItem>
                <SelectItem value="high">{t('temperature.sensitivityOptions.high')}</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label>{t('temperature.layering')}</Label>
            <Select
              value={formData.layering_preference || PREFERENCE_DEFAULTS.layering_preference}
              onValueChange={(v) =>
                updateField('layering_preference', v as 'minimal' | 'moderate' | 'heavy')
              }
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="minimal">{t('temperature.layeringOptions.minimal')}</SelectItem>
                <SelectItem value="moderate">{t('temperature.layeringOptions.moderate')}</SelectItem>
                <SelectItem value="heavy">{t('temperature.layeringOptions.heavy')}</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          {(() => {
            const unit = formData.temperature_unit || PREFERENCE_DEFAULTS.temperature_unit;
            const isFahrenheit = unit === 'fahrenheit';
            const { cold, hot } = TEMPERATURE_THRESHOLDS_CELSIUS;
            const coldC = formData.cold_threshold ?? cold.default;
            const hotC = formData.hot_threshold ?? hot.default;
            const display = (celsius: number) => (isFahrenheit ? Math.round(toF(celsius)) : celsius);
            return (
              <>
                <div className="space-y-2">
                  <Label>{t('temperature.coldThreshold', { unit: isFahrenheit ? '\u00b0F' : '\u00b0C' })}</Label>
                  <Input
                    type="number"
                    value={display(coldC)}
                    onBlur={() => saveStagedField('cold_threshold')}
                    onChange={(event) => {
                      const raw = event.target.value === '' ? display(cold.default) : parseInt(event.target.value);
                      updateField('cold_threshold', isFahrenheit ? Math.round(toCelsius(raw)) : raw, false);
                    }}
                    min={display(cold.min)}
                    max={display(cold.max)}
                  />
                </div>
                <div className="space-y-2">
                  <Label>{t('temperature.hotThreshold', { unit: isFahrenheit ? '\u00b0F' : '\u00b0C' })}</Label>
                  <Input
                    type="number"
                    value={display(hotC)}
                    onBlur={() => saveStagedField('hot_threshold')}
                    onChange={(event) => {
                      const raw = event.target.value === '' ? display(hot.default) : parseInt(event.target.value);
                      updateField('hot_threshold', isFahrenheit ? Math.round(toCelsius(raw)) : raw, false);
                    }}
                    min={display(hot.min)}
                    max={display(hot.max)}
                  />
                </div>
              </>
            );
          })()}
        </div>
      </CardContent>
    </Card>
  );
}
