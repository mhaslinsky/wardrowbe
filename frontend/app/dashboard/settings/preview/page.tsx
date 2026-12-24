'use client';

import { PreviewPhotoSettings } from '@/components/preview-photo-settings';
import { SettingsScreen } from '@/components/settings/settings-screen';

export default function PreviewPhotoPage() {
  return <SettingsScreen place="previewPhoto"><PreviewPhotoSettings /></SettingsScreen>;
}
