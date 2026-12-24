'use client';

import { Loader2, Navigation } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { ChoiceRow } from '@/components/settings/choice-row';
import { FIELD, SettingsPart, SettingsRow, WIDE_FIELD, WORD_BUTTON } from '@/components/settings/rows';
import { Input } from '@/components/ui/input';
import { useLocationDetection } from '@/lib/hooks/use-location-detection';
import type { ProfileFieldsState } from '@/lib/hooks/use-profile-fields';
import { LOCATION_NAME_MAX_LENGTH } from '@/lib/location';
import { cn } from '@/lib/utils';

const TIMEZONES = [
  'UTC',
  'America/New_York',
  'America/Chicago',
  'America/Denver',
  'America/Los_Angeles',
  'Europe/London',
  'Europe/Paris',
  'Europe/Berlin',
  'Asia/Tokyo',
  'Asia/Shanghai',
  'Asia/Kolkata',
  'Asia/Kathmandu',
  'Asia/Dubai',
  'Australia/Sydney',
  'Pacific/Auckland',
] as const;

export function LocationSettings({ profile }: { profile: ProfileFieldsState }) {
  const t = useTranslations('settings');
  const tc = useTranslations('common');
  const tConst = useTranslations('constants');
  const { isGettingLocation, detectLocation } = useLocationDetection(profile);
  const { location_name: locationName = '', location_lat: locationLat = '', location_lon: locationLon = '', timezone = 'UTC' } = profile.values;

  return (
    <SettingsPart id="location" title={t('location.title')}>
      <div className="border-b py-1">
        <button type="button" className={WORD_BUTTON} onClick={detectLocation} disabled={isGettingLocation}>
          {isGettingLocation ? <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" /> : <Navigation aria-hidden="true" className="h-4 w-4" />}
          {t('location.useMyLocation')}
        </button>
        {!locationLat && !locationLon && <p className="pb-2 text-sm text-warning">{t('location.required')}</p>}
      </div>
      <SettingsRow wide label={t('location.cityLabel')} htmlFor="location-name">
        <Input
          id="location-name"
          className={WIDE_FIELD}
          value={locationName}
          maxLength={LOCATION_NAME_MAX_LENGTH}
          onChange={(event) => profile.changeLocationName(event.target.value)}
          onBlur={profile.saveLocationName}
          placeholder={t('location.cityPlaceholder')}
        />
      </SettingsRow>
      {([['location_lat', 'latitude', locationLat, '51.5074'], ['location_lon', 'longitude', locationLon, '-0.1278']] as const).map(([field, label, value, example]) => (
        <SettingsRow key={field} label={t(`location.${label}`)} htmlFor={field}>
          <Input
            id={field}
            type="number"
            step="0.000001"
            className={cn(FIELD, 'w-36')}
            value={value}
            onChange={(event) => profile.changeCoordinate(field, event.target.value)}
            onBlur={profile.saveCoordinates}
            placeholder={tc('example', { value: example })}
          />
        </SettingsRow>
      ))}
      <ChoiceRow
        label={t('location.timezone')}
        value={timezone}
        options={TIMEZONES.map((zone) => ({ value: zone, label: tConst(`timezones.${zone}`) }))}
        onChange={(value) => { void profile.commit({ timezone: value }); }}
      />
    </SettingsPart>
  );
}
