import type { UserProfile } from '@/lib/hooks/use-user';

const CM_TO_IN = 0.393701;
const IN_TO_CM = 2.54;
const KG_TO_LBS = 2.20462;
const LBS_TO_KG = 0.453592;

export type UnitSystem = 'metric' | 'imperial';

export function convertMeasurement(value: number, key: string, from: string, to: string): number {
  if (from === to) return value;
  const isWeight = key === 'weight';
  if (from === 'metric' && to === 'imperial') {
    return Math.round((isWeight ? value * KG_TO_LBS : value * CM_TO_IN) * 10) / 10;
  }
  return Math.round((isWeight ? value * LBS_TO_KG : value * IN_TO_CM) * 10) / 10;
}

export const BODY_MEASUREMENT_FIELDS = [
  { key: 'height', unitMetric: 'cm', unitImperial: 'in', exampleMetric: '178', exampleImperial: '70' },
  { key: 'weight', unitMetric: 'kg', unitImperial: 'lbs', exampleMetric: '75', exampleImperial: '165' },
  { key: 'chest', unitMetric: 'cm', unitImperial: 'in', exampleMetric: '96', exampleImperial: '38' },
  { key: 'waist', unitMetric: 'cm', unitImperial: 'in', exampleMetric: '82', exampleImperial: '32' },
  { key: 'hips', unitMetric: 'cm', unitImperial: 'in', exampleMetric: '98', exampleImperial: '39' },
  { key: 'inseam', unitMetric: 'cm', unitImperial: 'in', exampleMetric: '81', exampleImperial: '32' },
] as const;

export const NUMERIC_MEASUREMENT_KEYS: readonly string[] = BODY_MEASUREMENT_FIELDS.map((field) => field.key);

export type ProfileFields = {
  location_name: string;
  location_lat: string;
  location_lon: string;
  timezone: string;
  body_measurements: Record<string, string>;
};

export function displayProfile(profile: Partial<UserProfile>, unitSystem: UnitSystem): ProfileFields {
  return {
    location_name: profile.location_name || '',
    location_lat: profile.location_lat?.toString() || '',
    location_lon: profile.location_lon?.toString() || '',
    timezone: profile.timezone || 'UTC',
    body_measurements: Object.fromEntries(Object.entries(profile.body_measurements || {}).map(([key, value]) => [
      key, String(NUMERIC_MEASUREMENT_KEYS.includes(key) && typeof value === 'number'
        ? convertMeasurement(value, key, 'metric', unitSystem) : value),
    ])),
  };
}
