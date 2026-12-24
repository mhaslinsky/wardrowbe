'use client';

import { useState } from 'react';
import { FitProfileSettings } from '@/components/fit-profile-settings';
import { BodyMeasurementSettings } from '@/components/settings/body-measurement-settings';
import { SettingsScreen, type Saves } from '@/components/settings/settings-screen';
import { useProfileFields } from '@/lib/hooks/use-profile-fields';

export default function FitPage() {
  const profile = useProfileFields('fit');
  const [fitProfile, setFitProfile] = useState<Saves>({ busy: false, failed: false });
  return (
    <SettingsScreen place="fit" saves={[profile, fitProfile]} errors={profile.errors}>
      <BodyMeasurementSettings profile={profile} />
      <FitProfileSettings onSaves={setFitProfile} />
    </SettingsScreen>
  );
}
