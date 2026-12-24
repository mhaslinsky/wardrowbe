'use client';

import { RecommendationSettings } from '@/components/settings/recommendation-settings';
import { SettingsScreen } from '@/components/settings/settings-screen';
import { StandingRulesSettings } from '@/components/settings/standing-rules-settings';
import { StyleProfileSettings } from '@/components/settings/style-profile-settings';
import { WeatherSettings } from '@/components/settings/weather-settings';
import { usePreferenceFields } from '@/lib/hooks/use-preference-fields';

export default function SuggestionsPage() {
  const preferences = usePreferenceFields('suggestions');
  return (
    <SettingsScreen place="suggestions" saves={[preferences]}>
      <StyleProfileSettings preferences={preferences} />
      <WeatherSettings preferences={preferences} />
      <StandingRulesSettings preferences={preferences} />
      <RecommendationSettings preferences={preferences} />
    </SettingsScreen>
  );
}
