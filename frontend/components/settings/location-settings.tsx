'use client';

import { Loader2, MapPin, Navigation } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { useLocationDetection } from '@/lib/hooks/use-location-detection';
import { useScrollToHash } from '@/lib/hooks/use-scroll-to-hash';
import type { ProfileFieldsState } from '@/lib/hooks/use-profile-fields';
import { LOCATION_NAME_MAX_LENGTH } from '@/lib/location';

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
  const part = useScrollToHash<HTMLDivElement>('location');
  const { isGettingLocation, detectLocation } = useLocationDetection(profile);
  const { location_name: locationName = '', location_lat: locationLat = '', location_lon: locationLon = '', timezone = 'UTC' } = profile.values;

  return (
    <Card id="location" ref={part} className="scroll-mt-4 lg:scroll-mt-20">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <MapPin className="h-5 w-5" />
          {t('location.title')}
        </CardTitle>
        <CardDescription>
          {t('location.description')}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-2">
          <Label>{t('location.cityLabel')}</Label>
          <Input
            value={locationName}
            maxLength={LOCATION_NAME_MAX_LENGTH}
            onChange={(event) => profile.changeLocationName(event.target.value)}
            onBlur={() => profile.saveLocationName()}
            placeholder={t('location.cityPlaceholder')}
          />
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label>{t('location.latitude')}</Label>
            <Input
              type="number"
              step="0.000001"
              value={locationLat}
              onChange={(event) => profile.changeCoordinate('location_lat', event.target.value)}
              onBlur={() => profile.saveCoordinates()}
              placeholder={tc('example', { value: '51.5074' })}
            />
          </div>
          <div className="space-y-2">
            <Label>{t('location.longitude')}</Label>
            <Input
              type="number"
              step="0.000001"
              value={locationLon}
              onChange={(event) => profile.changeCoordinate('location_lon', event.target.value)}
              onBlur={() => profile.saveCoordinates()}
              placeholder={tc('example', { value: '-0.1278' })}
            />
          </div>
        </div>
        <div className="space-y-2">
          <Label>{t('location.timezone')}</Label>
          <Select value={timezone} onValueChange={(value) => { void profile.commit({ timezone: value }); }}>
            <SelectTrigger>
              <SelectValue placeholder={t('location.selectTimezone')} />
            </SelectTrigger>
            <SelectContent>
              {TIMEZONES.map((zone) => <SelectItem key={zone} value={zone}>{tConst(`timezones.${zone}`)}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        <div className="flex gap-2">
          <Button
            variant="outline"
            onClick={detectLocation}
            disabled={isGettingLocation}
          >
            {isGettingLocation ? (
              <Loader2 className="h-4 w-4 mr-2 animate-spin" />
            ) : (
              <Navigation className="h-4 w-4 mr-2" />
            )}
            {t('location.useMyLocation')}
          </Button>

        </div>
        {!locationLat && !locationLon && (
          <p className="text-sm text-warning">
            {t('location.required')}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
