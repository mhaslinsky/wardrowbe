'use client';

import { FitProfileSettings } from '@/components/fit-profile-settings';
import { BodyMeasurementSettings } from '@/components/settings/body-measurement-settings';
import { SettingsScreen } from '@/components/settings/settings-screen';
import { useProfileFields } from '@/lib/hooks/use-profile-fields';

export default function FitPage() {
  const profile = useProfileFields('fit');
  return (
    <SettingsScreen place="fit" saves={[profile]} errors={profile.errors}>
      <BodyMeasurementSettings profile={profile} />
      <FitProfileSettings />
    </SettingsScreen>
  );
}
