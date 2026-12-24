import type { ProfileFields } from '@/lib/measurements';
import type { Preferences } from '@/lib/types';

/** Which page edits a saved preference. A page saves and reports only its own. */
export const PREFERENCE_PAGES = {
  colors: ['color_favorites', 'color_avoid', 'color_avoid_scopes', 'color_season'],
  washing: ['wash_intervals', 'laundry_modes'],
  suggestions: [
    'style_profile', 'active_start_hour', 'active_end_hour', 'temperature_unit', 'temperature_sensitivity',
    'layering_preference', 'cold_threshold', 'hot_threshold', 'standing_rules', 'default_occasion',
    'options_per_day', 'variety_level', 'avoid_repeat_days', 'prefer_underused_items', 'suggest_underwear',
  ],
  account: ['ai_endpoints'],
} as const satisfies Record<string, readonly (keyof Preferences)[]>;

export const PROFILE_PAGES = {
  fit: ['body_measurements'],
  account: ['location_name', 'location_lat', 'location_lon', 'timezone'],
} as const satisfies Record<string, readonly (keyof ProfileFields)[]>;
