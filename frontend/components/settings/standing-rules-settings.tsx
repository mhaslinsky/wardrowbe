'use client';

import { useTranslations } from 'next-intl';
import { SettingsPart } from '@/components/settings/rows';
import { Textarea } from '@/components/ui/textarea';
import type { PreferenceFields } from '@/lib/hooks/use-preference-fields';

export function StandingRulesSettings({ preferences }: { preferences: PreferenceFields }) {
  const t = useTranslations('settings');
  const { values, standingRulesError, changeStandingRules, saveStandingRules } = preferences;

  return (
    <SettingsPart title={t('standingRules.title')} hint={t('standingRules.description')}>
      <Textarea
        aria-label={t('standingRules.label')}
        rows={5}
        className="rounded-none border-0 border-b bg-transparent px-0 text-text focus-visible:ring-inset focus-visible:ring-offset-0"
        value={(values.standing_rules || []).join('\n')}
        onChange={(event) => changeStandingRules(event.target.value)}
        onBlur={(event) => saveStandingRules(event.target.value)}
        aria-invalid={standingRulesError}
        aria-describedby={standingRulesError ? 'standing-rules-error' : undefined}
      />
      {standingRulesError && <p id="standing-rules-error" role="alert" className="pt-2 text-sm text-destructive">{t('standingRules.limit')}</p>}
    </SettingsPart>
  );
}
