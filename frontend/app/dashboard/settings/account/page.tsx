'use client';

import { useState } from 'react';
import { AccessTokenSettings } from '@/components/access-token-settings';
import { AccountSettings } from '@/components/settings/account-settings';
import { AIEndpointSettings } from '@/components/settings/ai-endpoint-settings';
import { LocationSettings } from '@/components/settings/location-settings';
import { ResetSettings } from '@/components/settings/reset-settings';
import { SettingsScreen } from '@/components/settings/settings-screen';
import { usePreferenceFields } from '@/lib/hooks/use-preference-fields';
import { useProfileFields } from '@/lib/hooks/use-profile-fields';

export default function AccountPage() {
  const preferences = usePreferenceFields('account');
  const profile = useProfileFields('account');
  const [resetting, setResetting] = useState(false);
  return (
    <SettingsScreen place="account" saves={[preferences, profile]} errors={profile.errors} disabled={resetting}>
      <AccountSettings profile={profile.profile} />
      <LocationSettings profile={profile} />
      <AccessTokenSettings />
      <AIEndpointSettings preferences={preferences} />
      <ResetSettings preferences={preferences} waitFor={profile.wait} onRunning={setResetting} />
    </SettingsScreen>
  );
}
