'use client';

import { RotateCcw } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { SettingsPart, WORD_BUTTON } from '@/components/settings/rows';
import type { PreferenceFields } from '@/lib/hooks/use-preference-fields';
import { useSaveErrorToast } from '@/lib/hooks/use-settings-saves';
import { cn } from '@/lib/utils';

/** Puts every preference back, whichever page it is on. */
export function ResetSettings({ preferences, waitFor, onRunning }: {
  preferences: PreferenceFields;
  waitFor: () => Promise<void>;
  onRunning: (running: boolean) => void;
}) {
  const t = useTranslations('settings');
  const reportError = useSaveErrorToast();

  const handleReset = async () => {
    if (!confirm(t('confirmReset'))) return;
    onRunning(true);
    try {
      await Promise.all([waitFor(), preferences.reset()]);
    } catch (error) {
      reportError(error);
    } finally {
      onRunning(false);
    }
  };

  return (
    <SettingsPart>
      <button type="button" className={cn(WORD_BUTTON, 'mt-1 text-destructive')} aria-describedby="reset-scope" onClick={handleReset}>
        <RotateCcw aria-hidden="true" className="h-4 w-4" />
        {t('reset')}
      </button>
      <p id="reset-scope" className="text-sm text-muted-foreground">{t('resetScope')}</p>
    </SettingsPart>
  );
}
