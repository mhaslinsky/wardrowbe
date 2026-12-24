'use client';

import { useTranslations } from 'next-intl';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import { Slider } from '@/components/ui/slider';
import { STYLE_SCORE } from '@/lib/generated/scales';
import type { PreferenceFields } from '@/lib/hooks/use-preference-fields';
import { DEFAULT_STYLE_PROFILE } from '@/lib/preferences';

function StyleSlider({
  label,
  value,
  onChange,
  onCommit,
}: {
  label: string;
  value: number;
  onChange: (value: number) => void;
  onCommit: (value: number) => void;
}) {
  return (
    <div className="space-y-2">
      <div className="flex justify-between items-center">
        <Label>{label}</Label>
        <span className="text-sm text-muted-foreground">{value}%</span>
      </div>
      <Slider
        value={[value]}
        onValueChange={(values) => onChange(values[0])}
        onValueCommit={(values) => onCommit(values[0])}
        min={STYLE_SCORE.min}
        max={STYLE_SCORE.max}
        step={10}
      />
    </div>
  );
}

export function StyleProfileSettings({ preferences }: { preferences: PreferenceFields }) {
  const t = useTranslations('settings');
  const tConst = useTranslations('constants');
  const { values: formData, updateStyleProfile } = preferences;

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('styleProfile.title')}</CardTitle>
        <CardDescription>
          {t('styleProfile.description')}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        <StyleSlider
          label={tConst('styles.casual')}
          value={formData.style_profile?.casual ?? DEFAULT_STYLE_PROFILE.casual}
          onChange={(value) => updateStyleProfile('casual', value)}
          onCommit={(value) => updateStyleProfile('casual', value, true)}
        />
        <StyleSlider
          label={tConst('styles.formal')}
          value={formData.style_profile?.formal ?? DEFAULT_STYLE_PROFILE.formal}
          onChange={(value) => updateStyleProfile('formal', value)}
          onCommit={(value) => updateStyleProfile('formal', value, true)}
        />
        <StyleSlider
          label={tConst('styles.sporty')}
          value={formData.style_profile?.sporty ?? DEFAULT_STYLE_PROFILE.sporty}
          onChange={(value) => updateStyleProfile('sporty', value)}
          onCommit={(value) => updateStyleProfile('sporty', value, true)}
        />
        <StyleSlider
          label={tConst('styles.minimalist')}
          value={formData.style_profile?.minimalist ?? DEFAULT_STYLE_PROFILE.minimalist}
          onChange={(value) => updateStyleProfile('minimalist', value)}
          onCommit={(value) => updateStyleProfile('minimalist', value, true)}
        />
        <StyleSlider
          label={tConst('styles.bold')}
          value={formData.style_profile?.bold ?? DEFAULT_STYLE_PROFILE.bold}
          onChange={(value) => updateStyleProfile('bold', value)}
          onCommit={(value) => updateStyleProfile('bold', value, true)}
        />
      </CardContent>
    </Card>
  );
}
