'use client';

import { SettingsScreen } from '@/components/settings/settings-screen';
import { WashingPreferences } from '@/components/settings/washing-preferences';
import { usePreferenceFields } from '@/lib/hooks/use-preference-fields';

export default function WashingPage() {
  const preferences = usePreferenceFields('washing');
  return <SettingsScreen place="washing" saves={[preferences]}><WashingPreferences preferences={preferences} /></SettingsScreen>;
}
