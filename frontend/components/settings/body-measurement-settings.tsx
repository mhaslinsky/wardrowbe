'use client';

import { Ruler } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import type { ProfileFieldsState } from '@/lib/hooks/use-profile-fields';
import { BODY_MEASUREMENT_FIELDS } from '@/lib/measurements';

export function BodyMeasurementSettings({ profile }: { profile: ProfileFieldsState }) {
  const t = useTranslations('settings');
  const tc = useTranslations('common');
  const { unitSystem, toggleUnits, changeMeasurement, saveMeasurements } = profile;
  const measurements = profile.values.body_measurements || {};

  return (
    <Card data-posthog-measurements>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Ruler className="h-5 w-5" />
          {t('body.title')}
        </CardTitle>
        <CardDescription>{t('body.description')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        <div className="flex items-center justify-between">
          <Label>{t('body.unitSystem')}</Label>
          <Button variant="outline" size="sm" onClick={toggleUnits}>
            {unitSystem === 'metric' ? t('body.metric') : t('body.imperial')}
          </Button>
        </div>

        <div>
          <Label className="text-muted-foreground mb-3 block">{t('body.bodyLabel')}</Label>
          <div className="grid gap-3 sm:grid-cols-2">
            {BODY_MEASUREMENT_FIELDS.map((field) => {
              const unit = unitSystem === 'metric' ? field.unitMetric : field.unitImperial;
              const placeholder = tc('example', { value: unitSystem === 'metric' ? field.exampleMetric : field.exampleImperial });
              return (
                <div key={field.key} className="space-y-1">
                  <Label className="text-sm">{t(`body.fields.${field.key}`)}</Label>
                  <div className="flex items-center gap-2">
                    <Input
                      type="number"
                      step="0.1"
                      min="0"
                      value={measurements[field.key] ?? ''}
                      onChange={(event) => changeMeasurement(field.key, event.target.value)}
                      onBlur={saveMeasurements}
                      placeholder={placeholder}
                      className="flex-1"
                    />
                    <span className="text-sm text-muted-foreground min-w-[2rem] text-center">{unit}</span>
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        <div>
          <Label className="text-muted-foreground mb-3 block">{t('body.sizesLabel')}</Label>
          <div className="grid gap-3 sm:grid-cols-2">
            {Object.entries({
              shirt_size: t('body.sizeFields.shirtSize'),
              pants_size: t('body.sizeFields.pantsSize'),
              dress_size: t('body.sizeFields.dressSize'),
              shoe_size: t('body.sizeFields.shoeSize'),
            }).map(([key, label]) => (
              <div key={key} className="space-y-1">
                <Label className="text-sm">{label}</Label>
                <Input
                  value={measurements[key] ?? ''}
                  onChange={(event) => changeMeasurement(key, event.target.value)}
                  onBlur={saveMeasurements}
                  placeholder={t(`body.sizePlaceholders.${key}`)}
                />
              </div>
            ))}
          </div>
        </div>

      </CardContent>
    </Card>
  );
}
