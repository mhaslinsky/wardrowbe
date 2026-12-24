'use client';

import { LookSettings } from '@/components/look-settings';
import { SettingsScreen } from '@/components/settings/settings-screen';

export default function LookPage() {
  return <SettingsScreen place="look"><LookSettings /></SettingsScreen>;
}
