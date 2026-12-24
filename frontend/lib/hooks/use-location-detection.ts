'use client';

import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import type { ProfileFieldsState } from '@/lib/hooks/use-profile-fields';
import {
  formatReverseGeocodedLocation,
  getNetworkLocationUrl,
  isNetworkLocationFallbackEnabled,
  resolveNetworkLocation,
} from '@/lib/location';

/** Fills in the location from the device, or from the network when the device cannot tell. */
export function useLocationDetection(profile: ProfileFieldsState) {
  const t = useTranslations('settings');
  const [isGettingLocation, setIsGettingLocation] = useState(false);

  const detectLocationFromNetwork = async () => {
    const response = await fetch(getNetworkLocationUrl(), {
      headers: { Accept: 'application/json' },
    });

    if (!response.ok) {
      throw new Error(
        t('location.errors.networkLookupFailed', {
          status: `${response.status}${response.statusText ? ` ${response.statusText}` : ''}`,
        })
      );
    }

    const data = await response.json();
    const resolved = resolveNetworkLocation(data, profile.values.timezone || 'UTC');
    profile.clearError('location_lat');
    profile.clearError('location_lon');
    if (resolved.locationName) profile.clearError('location_name');
    void profile.commit({
      location_lat: resolved.lat,
      location_lon: resolved.lon,
      ...(resolved.locationName ? { location_name: resolved.locationName } : {}),
      ...(resolved.timezone ? { timezone: resolved.timezone } : {}),
    }, { atomic: true });
    return resolved;
  };

  const describeGeolocationFailure = (error: GeolocationPositionError): string => {
    switch (error.code) {
      case error.PERMISSION_DENIED:
        return t('location.errors.geolocationDenied');
      case error.POSITION_UNAVAILABLE:
        return t('location.errors.geolocationUnavailable');
      case error.TIMEOUT:
        return t('location.errors.geolocationTimeout');
      default:
        return error.message
          ? t('location.errors.geolocationFailed', { message: error.message })
          : t('location.errors.geolocationFailedGeneric');
    }
  };

  const detectLocation = () => {
    setIsGettingLocation(true);
    const finalizeFromCoordinates = async (lat: string, lon: string) => {
      // Reverse geocode to get city name
      try {
        const response = await fetch(
          `https://nominatim.openstreetmap.org/reverse?lat=${lat}&lon=${lon}&format=json`,
          { headers: { 'User-Agent': 'WardrobeAI/1.0' } }
        );
        if (response.ok) {
          const data = await response.json();
          const nextLocationName = formatReverseGeocodedLocation(data);
          if (nextLocationName) {
            return nextLocationName;
          }
        }
      } catch {
        // Ignore geocoding errors, we still have coordinates
      }

      return undefined;
    };

    const fallbackToNetworkLocation = async (reason?: string) => {
      if (!isNetworkLocationFallbackEnabled()) {
        toast.error(reason || t('location.errors.unableToDetect'));
        setIsGettingLocation(false);
        return;
      }
      try {
        await detectLocationFromNetwork();
        toast.success(
          reason
            ? t('location.approximateDetectedWithReason', { reason })
            : t('location.approximateDetected')
        );
      } catch (fallbackError) {
        const fallbackMessage = fallbackError instanceof Error
          ? fallbackError.message
          : t('location.errors.unableToDetect');
        toast.error(fallbackMessage);
      } finally {
        setIsGettingLocation(false);
      }
    };

    if (!navigator.geolocation) {
      void fallbackToNetworkLocation(t('location.errors.geolocationUnsupported'));
      return;
    }

    navigator.geolocation.getCurrentPosition(
      async (position) => {
        const lat = position.coords.latitude.toFixed(6);
        const lon = position.coords.longitude.toFixed(6);
        const originalName = profile.current.current.location_name;
        profile.clearError('location_lat');
        profile.clearError('location_lon');
        const coordinatesSaved = profile.commit({ location_lat: lat, location_lon: lon }, { atomic: true });
        const name = await finalizeFromCoordinates(lat, lon);
        await coordinatesSaved;
        const confirmed = profile.confirmed();
        const coordinatesMatch = Number(confirmed.location_lat) === Number(lat) && Number(confirmed.location_lon) === Number(lon);
        const current = profile.current.current;
        if (coordinatesMatch && name && Number(current.location_lat) === Number(lat) && Number(current.location_lon) === Number(lon) && current.location_name === originalName) {
          void profile.commit({ location_name: name });
        }
        setIsGettingLocation(false);
        if (coordinatesMatch) toast.success(t('location.detected'));
      },
      (error) => {
        void fallbackToNetworkLocation(describeGeolocationFailure(error));
      },
      { enableHighAccuracy: true, timeout: 10000 }
    );
  };

  return { isGettingLocation, detectLocation };
}
