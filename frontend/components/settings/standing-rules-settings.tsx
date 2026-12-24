'use client';

import { useTranslations } from 'next-intl';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import type { PreferenceFields } from '@/lib/hooks/use-preference-fields';

export function StandingRulesSettings({ preferences }: { preferences: PreferenceFields }) {
  const t = useTranslations('settings');
  const { values: formData, standingRulesError, changeStandingRules, saveStandingRules } = preferences;

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('standingRules.title')}</CardTitle>
        <CardDescription>{t('standingRules.description')}</CardDescription>
      </CardHeader>
      <CardContent>
        <Label htmlFor="standing-rules">{t('standingRules.label')}</Label>
        <Textarea
          id="standing-rules"
          rows={5}
          value={(formData.standing_rules || []).join('\n')}
          onChange={(event) => changeStandingRules(event.target.value)}
          onBlur={(event) => saveStandingRules(event.target.value)}
          aria-invalid={standingRulesError}
          aria-describedby={standingRulesError ? 'standing-rules-error' : undefined}
        />
        {standingRulesError && <p id="standing-rules-error" role="alert" className="text-sm text-destructive">{t('standingRules.limit')}</p>}
      </CardContent>
    </Card>
  );
}
