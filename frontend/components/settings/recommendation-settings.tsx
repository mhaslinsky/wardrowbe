'use client';

import { useTranslations } from 'next-intl';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Switch } from '@/components/ui/switch';
import { PREFERENCE_DEFAULTS } from '@/lib/generated/preference-defaults';
import { AVOID_REPEAT_DAYS } from '@/lib/generated/scales';
import type { PreferenceFields } from '@/lib/hooks/use-preference-fields';
import { useOccasionOptions } from '@/lib/hooks/use-translated-constants';

export function RecommendationSettings({ preferences }: { preferences: PreferenceFields }) {
  const t = useTranslations('settings');
  const { saved, values: formData, updateField, saveStagedField } = preferences;
  const occasions = useOccasionOptions([formData.default_occasion, saved?.default_occasion]);

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('recommendations.title')}</CardTitle>
        <CardDescription>
          {t('recommendations.description')}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label>{t('recommendations.defaultOccasion')}</Label>
            <Select
              value={formData.default_occasion || PREFERENCE_DEFAULTS.default_occasion}
              onValueChange={(v) => updateField('default_occasion', v)}
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {occasions.map((o) => (
                  <SelectItem key={o.value} value={o.value}>
                    {o.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-2">
            <Label htmlFor="options-per-day">{t('recommendations.optionsPerDay')}</Label>
            <Select
              value={formData.options_per_day == null ? 'default' : String(formData.options_per_day)}
              onValueChange={(value) => updateField('options_per_day', value === 'default' ? null : Number(value))}
            >
              <SelectTrigger id="options-per-day">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="default">{t('recommendations.optionsPerDayDefault')}</SelectItem>
                {[1, 2, 3, 4, 5].map((count) => (
                  <SelectItem key={count} value={String(count)}>{count}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-2">
            <Label>{t('recommendations.varietyLevel')}</Label>
            <Select
              value={formData.variety_level || PREFERENCE_DEFAULTS.variety_level}
              onValueChange={(v) =>
                updateField('variety_level', v as 'low' | 'moderate' | 'high')
              }
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="low">{t('recommendations.varietyOptions.low')}</SelectItem>
                <SelectItem value="moderate">{t('recommendations.varietyOptions.moderate')}</SelectItem>
                <SelectItem value="high">{t('recommendations.varietyOptions.high')}</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label>{t('recommendations.avoidRepeatDays')}</Label>
            <Input
              type="number"
              value={formData.avoid_repeat_days ?? AVOID_REPEAT_DAYS.default}
              onChange={(event) => updateField('avoid_repeat_days', event.target.value === '' ? AVOID_REPEAT_DAYS.default : parseInt(event.target.value), false)}
              onBlur={() => saveStagedField('avoid_repeat_days')}
              min={AVOID_REPEAT_DAYS.min}
              max={AVOID_REPEAT_DAYS.max}
            />
          </div>
          <div className="space-y-2">
            <Label>{t('recommendations.preferUnderused')}</Label>
            <Select
              value={
                (formData.prefer_underused_items ?? PREFERENCE_DEFAULTS.prefer_underused_items)
                  ? 'yes'
                  : 'no'
              }
              onValueChange={(v) => updateField('prefer_underused_items', v === 'yes')}
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="yes">{t('recommendations.yes')}</SelectItem>
                <SelectItem value="no">{t('recommendations.no')}</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>
        <div className="flex items-center justify-between gap-4">
          <div className="space-y-1">
            <Label htmlFor="suggest-underwear">{t('recommendations.suggestUnderwear')}</Label>
            <p className="text-sm text-muted-foreground">{t('recommendations.suggestUnderwearHint')}</p>
          </div>
          <Switch
            id="suggest-underwear"
            checked={formData.suggest_underwear ?? false}
            onCheckedChange={(checked) => updateField('suggest_underwear', checked)}
          />
        </div>
      </CardContent>
    </Card>
  );
}
