'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslations } from 'next-intl';
import { useAutosaveFields } from '@/lib/hooks/use-autosave-fields';
import { useSaveErrorToast, useSaveOnLeave, useSettingsOwner } from '@/lib/hooks/use-settings-saves';
import { useUpdateUserProfile, type UserProfileUpdate } from '@/lib/hooks/use-user';
import { convertMeasurement, displayProfile, NUMERIC_MEASUREMENT_KEYS, type ProfileFields, type UnitSystem } from '@/lib/measurements';
import { PROFILE_PAGES } from '@/lib/settings-fields';

const COORDINATES = ['location_lat', 'location_lon'] as const;
type Coordinate = (typeof COORDINATES)[number];
const LIMITS: Record<Coordinate, number> = { location_lat: 90, location_lon: 180 };

const measurementUnitsByUser = new Map<string, UnitSystem>();

/** Metric or imperial, the same on every page that shows measurements. */
function useMeasurementUnits(owner?: string) {
  const [unitSystem, setUnitSystem] = useState<UnitSystem>(() => {
    if (owner && measurementUnitsByUser.has(owner)) return measurementUnitsByUser.get(owner)!;
    if (typeof window !== 'undefined') {
      return (localStorage.getItem('wardrowbe_unit_system') as UnitSystem) || 'metric';
    }
    return 'metric';
  });
  const unitSystemRef = useRef(unitSystem);
  if (owner && !measurementUnitsByUser.has(owner)) measurementUnitsByUser.set(owner, unitSystem);
  unitSystemRef.current = (owner && measurementUnitsByUser.get(owner)) || unitSystem;
  useEffect(() => {
    const synchronize = (event?: Event) => {
      const change = event as CustomEvent<{ owner?: string; units: UnitSystem }> | undefined;
      if (change && change.detail.owner !== owner) return;
      const selected = change?.detail.units || (owner && measurementUnitsByUser.get(owner));
      if (selected) { unitSystemRef.current = selected; setUnitSystem(selected); }
    };
    synchronize();
    window.addEventListener('wardrowbe-units', synchronize);
    return () => window.removeEventListener('wardrowbe-units', synchronize);
  }, [owner]);

  const chooseUnits = (units: UnitSystem) => {
    unitSystemRef.current = units;
    if (owner) measurementUnitsByUser.set(owner, units);
    setUnitSystem(units);
    localStorage.setItem('wardrowbe_unit_system', units);
    window.dispatchEvent(new CustomEvent('wardrowbe-units', { detail: { owner, units } }));
  };
  return { unitSystem, unitSystemRef, chooseUnits };
}

/** The saved location, time zone and measurements as editable fields for one page. */
export function useProfileFields(page: keyof typeof PROFILE_PAGES) {
  const isShown = (key: keyof ProfileFields) => (PROFILE_PAGES[page] as readonly (keyof ProfileFields)[]).includes(key);
  const t = useTranslations('settings');
  const { owner, profile, isLoading } = useSettingsOwner();
  const updateUserProfile = useUpdateUserProfile({ toastsOwnErrors: true });
  const reportSaveError = useSaveErrorToast();
  const { unitSystem, unitSystemRef, chooseUnits } = useMeasurementUnits(owner);
  const [errors, setErrors] = useState<Partial<Record<keyof ProfileFields, string>>>({});
  const clearError = (key: keyof ProfileFields) => setErrors((previous) => { const next = { ...previous }; delete next[key]; return next; });

  const initialProfile = useMemo(() => profile ? displayProfile(profile, unitSystemRef.current) : undefined, [profile, unitSystemRef]);
  const autosave = useAutosaveFields<ProfileFields>(initialProfile, async (patch) => {
    const payload: UserProfileUpdate = {};
    if ('location_name' in patch) payload.location_name = patch.location_name;
    if ('timezone' in patch) payload.timezone = patch.timezone;
    if ('location_lat' in patch) payload.location_lat = Number(patch.location_lat);
    if ('location_lon' in patch) payload.location_lon = Number(patch.location_lon);
    if ('body_measurements' in patch) {
      const parsed = Object.fromEntries(Object.entries(patch.body_measurements || {})
        .filter(([, value]) => value.trim())
        .map(([key, value]) => [key, NUMERIC_MEASUREMENT_KEYS.includes(key)
          ? convertMeasurement(Number(value), key, unitSystemRef.current, 'metric') : value.trim()]));
      payload.body_measurements = Object.keys(parsed).length ? parsed : null;
    }
    return displayProfile(await updateUserProfile.mutateAsync(payload), unitSystemRef.current);
  }, reportSaveError, owner ? { resource: 'profile', user: owner } : undefined);

  const changeLocationName = (value: string) => { clearError('location_name'); autosave.stage({ location_name: value }); };
  const saveLocationName = () => {
    if (autosave.isStaged('location_name')) void autosave.commit({ location_name: autosave.current.current.location_name || '' });
  };

  const changeCoordinate = (key: Coordinate, value: string) => {
    clearError(key);
    autosave.stage({ [key]: value });
    const current = autosave.current.current;
    if (!COORDINATES.every((coordinate) => {
      const raw = current[coordinate] || '';
      return raw.trim() && Number.isFinite(Number(raw)) && Math.abs(Number(raw)) <= LIMITS[coordinate];
    })) autosave.cancelPending(...COORDINATES);
  };

  const checkCoordinates = () => {
    const current = autosave.current.current;
    const found: typeof errors = {};
    for (const coordinate of COORDINATES) {
      const raw = current[coordinate] || '';
      if (!raw.trim() || !Number.isFinite(Number(raw))) found[coordinate] = t('location.errors.invalidCoordinates');
      else if (Math.abs(Number(raw)) > LIMITS[coordinate]) found[coordinate] = t(coordinate === 'location_lat' ? 'location.errors.latitudeRange' : 'location.errors.longitudeRange');
    }
    setErrors((previous) => {
      const next = { ...previous }; delete next.location_lat; delete next.location_lon;
      return { ...next, ...found };
    });
    if (!Object.keys(found).length) return true;
    autosave.cancelPending(...COORDINATES);
    return false;
  };

  const saveCoordinates = () => {
    if (!COORDINATES.some((coordinate) => autosave.isStaged(coordinate)) || !checkCoordinates()) return;
    const current = autosave.current.current;
    void autosave.commit({ location_lat: current.location_lat!, location_lon: current.location_lon! }, { atomic: true });
  };

  const toggleUnits = () => {
    let conversion: { from: UnitSystem; to: UnitSystem };
    void autosave.transform('body_measurements', (values) => {
      conversion ??= { from: unitSystemRef.current, to: unitSystemRef.current === 'metric' ? 'imperial' : 'metric' };
      return Object.fromEntries(Object.entries(values || {}).map(([key, value]) => [key,
        NUMERIC_MEASUREMENT_KEYS.includes(key) && value.trim() && Number.isFinite(Number(value))
          ? String(convertMeasurement(Number(value), key, conversion.from, conversion.to)) : value,
      ]));
    }, () => chooseUnits(conversion.to)).catch(reportSaveError);
  };

  const invalidMeasurement = () => Object.entries(autosave.current.current.body_measurements || {}).find(([key, value]) =>
    NUMERIC_MEASUREMENT_KEYS.includes(key) && value.trim() && (!Number.isFinite(Number(value)) || Number(value) <= 0))?.[0];

  const changeMeasurement = (key: string, value: string) => {
    clearError('body_measurements');
    autosave.stage({ body_measurements: { ...autosave.current.current.body_measurements, [key]: value } });
    if (invalidMeasurement()) autosave.cancelPending('body_measurements');
  };

  const checkMeasurements = () => {
    const invalid = invalidMeasurement();
    if (invalid) {
      autosave.cancelPending('body_measurements');
      setErrors((previous) => ({ ...previous, body_measurements: t('body.errors.positiveNumber', { field: t(`body.fields.${invalid}`) }) }));
      return false;
    }
    clearError('body_measurements');
    return true;
  };

  const saveMeasurements = () => {
    if (!autosave.isStaged('body_measurements') || !checkMeasurements()) return;
    void autosave.commit({ body_measurements: autosave.current.current.body_measurements || {} });
  };

  // An invalid draft is still in its field when the person comes back.
  const checkedDrafts = useRef<unknown>(null);
  useEffect(() => {
    if (checkedDrafts.current === autosave.draftKeys) return;
    checkedDrafts.current = autosave.draftKeys;
    const drafts = autosave.draftKeys().filter(isShown);
    if (drafts.includes('body_measurements')) checkMeasurements();
    if (COORDINATES.some((coordinate) => drafts.includes(coordinate))) checkCoordinates();
  });

  useSaveOnLeave(autosave, () => {
    for (const key of autosave.draftKeys().filter(isShown)) {
      if (key === 'body_measurements') saveMeasurements();
      else if (key === 'location_name') saveLocationName();
      else if (key !== 'timezone') saveCoordinates();
    }
  });

  return {
    profile, isLoading, values: autosave.values, errors, clearError,
    busy: autosave.busy,
    failed: autosave.failed.some(isShown) || Object.keys(errors).length > 0,
    commit: autosave.commit, current: autosave.current, confirmed: autosave.confirmed, wait: autosave.wait,
    changeLocationName, saveLocationName, changeCoordinate, saveCoordinates,
    unitSystem, toggleUnits, changeMeasurement, saveMeasurements,
  };
}

export type ProfileFieldsState = ReturnType<typeof useProfileFields>;
