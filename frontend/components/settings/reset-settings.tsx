'use client';

import { RotateCcw } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';
import type { PreferenceFields } from '@/lib/hooks/use-preference-fields';
import { useSaveErrorToast } from '@/lib/hooks/use-settings-saves';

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
    <section className="space-y-2">
      <p id="reset-scope" className="text-sm text-muted-foreground">{t('resetScope')}</p>
      <Button type="button" variant="outline" className="h-11" aria-describedby="reset-scope" onClick={handleReset}>
        <RotateCcw aria-hidden="true" className="mr-2 h-4 w-4" />
        {t('reset')}
      </Button>
    </section>
  );
}
