'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useTranslations } from 'next-intl';
import { Loader2, RotateCcw } from 'lucide-react';
import { AccessTokenSettings } from '@/components/access-token-settings';
import { LookSettings } from '@/components/look-settings';
import { PreviewPhotoSettings } from '@/components/preview-photo-settings';
import { AccountSettings } from '@/components/settings/account-settings';
import { AIEndpointSettings } from '@/components/settings/ai-endpoint-settings';
import { BodyMeasurementSettings } from '@/components/settings/body-measurement-settings';
import { ColorSettings } from '@/components/settings/color-settings';
import { LocationSettings } from '@/components/settings/location-settings';
import { RecommendationSettings } from '@/components/settings/recommendation-settings';
import { StandingRulesSettings } from '@/components/settings/standing-rules-settings';
import { StyleProfileSettings } from '@/components/settings/style-profile-settings';
import { WashingPreferences } from '@/components/settings/washing-preferences';
import { WeatherSettings } from '@/components/settings/weather-settings';
import { Button } from '@/components/ui/button';
import { usePreferenceFields } from '@/lib/hooks/use-preference-fields';
import { useProfileFields } from '@/lib/hooks/use-profile-fields';
import { useSaveErrorToast } from '@/lib/hooks/use-settings-saves';

export default function SettingsPage() {
  const router = useRouter();
  const navigation = useTranslations('nav');
  useEffect(() => {
    const redirectFitProfile = () => {
      if (window.location.hash === '#fit-profile') router.replace('/dashboard/fit-profile');
    };
    redirectFitProfile();
    window.addEventListener('hashchange', redirectFitProfile);
    return () => window.removeEventListener('hashchange', redirectFitProfile);
  }, [router]);
  const t = useTranslations('settings');
  const preferences = usePreferenceFields();
  const profile = useProfileFields();
  const reportError = useSaveErrorToast();
  const [resetting, setResetting] = useState(false);

  const handleReset = async () => {
    if (!confirm(t('confirmReset'))) return;
    setResetting(true);
    try {
      await Promise.all([profile.wait(), preferences.reset()]);
      preferences.clearStandingRulesError();
    } catch (error) {
      reportError(error);
    } finally {
      setResetting(false);
    }
  };

  const status = preferences.busy || profile.busy || resetting ? 'saving'
    : preferences.failed || profile.failed ? 'error' : 'saved';

  if (preferences.isLoading || profile.isLoading) {
    return (
      <div className="flex items-center justify-center py-16">
        <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">{t('title')}</h1>
          <p className="text-sm text-muted-foreground">
            {t('subtitle')}
          </p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" size="sm" onClick={handleReset} disabled={resetting}>
            <RotateCcw className="mr-2 h-4 w-4" />
            {t('reset')}
          </Button>
          {Object.entries(profile.errors).map(([key, message]) => <p key={key} role="alert" className="self-center text-sm text-destructive">{message}</p>)}
          <p role={status === 'error' ? 'alert' : 'status'} className={status === 'error' ? 'self-center text-sm text-destructive' : 'self-center text-sm text-muted-foreground'}>
            {t('autosave.' + status)}
          </p>
        </div>
      </div>

      <fieldset disabled={resetting} className="grid min-w-0 gap-6">
        <Link href="/dashboard/fit-profile" className="text-sm text-primary underline underline-offset-4">{navigation('fitProfile')}</Link>
        <LookSettings />
        <AccessTokenSettings />
        <AccountSettings profile={profile.profile} />
        <LocationSettings profile={profile} />
        <BodyMeasurementSettings profile={profile} />
        <ColorSettings preferences={preferences} />
        <StyleProfileSettings preferences={preferences} />
        <WeatherSettings preferences={preferences} />
        <StandingRulesSettings preferences={preferences} />
        <WashingPreferences preferences={preferences} />
        <RecommendationSettings preferences={preferences} />
        <AIEndpointSettings preferences={preferences} />
        <PreviewPhotoSettings />
      </fieldset>
    </div>
  );
}
