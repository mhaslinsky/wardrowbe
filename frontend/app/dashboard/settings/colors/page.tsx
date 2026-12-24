'use client';

import { ColorSettings } from '@/components/settings/color-settings';
import { SettingsScreen } from '@/components/settings/settings-screen';
import { usePreferenceFields } from '@/lib/hooks/use-preference-fields';

export default function ColorsPage() {
  const preferences = usePreferenceFields('colors');
  return <SettingsScreen place="colors" saves={[preferences]}><ColorSettings preferences={preferences} /></SettingsScreen>;
}
