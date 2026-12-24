'use client';

import { OutfitCountingSettings } from '@/components/outfit-regroup';
import type { PreferenceFields } from '@/lib/hooks/use-preference-fields';

export function WashingPreferences({ preferences }: { preferences: PreferenceFields }) {
  const { saved, values, updateField } = preferences;
  if (!saved?.wash_interval_defaults) return null;
  return (
    <OutfitCountingSettings
      values={values.wash_intervals ?? {}}
      defaults={saved.wash_interval_defaults}
      modes={values.laundry_modes ?? {}}
      saved={saved.outfit_identity_types ?? {}}
      onChange={(intervals) => updateField('wash_intervals', intervals)}
      onModeChange={(modes) => updateField('laundry_modes', modes)}
    />
  );
}
