'use client';

import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { useAutosaveFields } from '@/lib/hooks/use-autosave-fields';
import { usePreferences, useResetPreferences, useUpdatePreferences } from '@/lib/hooks/use-preferences';
import { useSaveErrorToast, useSaveOnLeave, useSettingsOwner } from '@/lib/hooks/use-settings-saves';
import { DEFAULT_STYLE_PROFILE } from '@/lib/preferences';
import { PREFERENCE_PAGES } from '@/lib/settings-fields';
import type { Preferences, StyleProfile } from '@/lib/types';

const toRules = (lines: string[]) => lines.map((rule) => rule.trim()).filter(Boolean);
const withinLimits = (rules: string[]) => rules.length <= 20 && rules.every((rule) => rule.length <= 300);

/** The saved preferences as editable fields for one page. Each field saves by itself. */
export function usePreferenceFields(page: keyof typeof PREFERENCE_PAGES) {
  const isShown = (key: keyof Preferences) => (PREFERENCE_PAGES[page] as readonly (keyof Preferences)[]).includes(key);
  const editsRules = isShown('standing_rules');
  const t = useTranslations('settings');
  const { owner, isLoading: isLoadingOwner } = useSettingsOwner();
  const { data: saved, isLoading } = usePreferences();
  const updatePreferences = useUpdatePreferences({ toastsOwnErrors: true });
  const resetPreferences = useResetPreferences({ toastsOwnErrors: true });
  const reportSaveError = useSaveErrorToast();
  // Only changed scopes are sent, because a full map would undo a change made on another device.
  const persist = (patch: Partial<Preferences>): Promise<Preferences> => {
    if (!patch.color_avoid_scopes) return updatePreferences.mutateAsync(patch);
    const stored = autosave.confirmed().color_avoid_scopes ?? {};
    const changed = Object.entries(patch.color_avoid_scopes).filter(([color, scope]) => stored[color] !== scope);
    return updatePreferences.mutateAsync({ ...patch, color_avoid_scopes: Object.fromEntries(changed) });
  };
  const autosave = useAutosaveFields<Preferences>(saved, persist, reportSaveError, owner ? { resource: 'preferences', user: owner } : undefined);
  const { values, isStaged, current: latest } = autosave;
  const [standingRulesError, setStandingRulesError] = useState(false);
  const activeStart = values.active_start_hour ?? saved?.default_active_start_hour ?? 0;
  const activeEnd = values.active_end_hour ?? saved?.default_active_end_hour ?? 21;
  const activeHoursInvalid = isShown('active_start_hour') && activeEnd - activeStart < 2;

  const updateField = <Key extends keyof Preferences>(key: Key, value: Preferences[Key], save = true) => {
    if (page === 'account') autosave.dismissResetError();
    const patch: Partial<Preferences> = { [key]: value };
    const current = autosave.current.current;
    if (key === 'color_favorites' && Array.isArray(value) && current.color_avoid?.some((color) => (value as string[]).includes(color))) {
      patch.color_avoid = (current.color_avoid || []).filter((color) => !(value as string[]).includes(color));
    } else if (key === 'color_avoid' && Array.isArray(value) && current.color_favorites?.some((color) => (value as string[]).includes(color))) {
      patch.color_favorites = (current.color_favorites || []).filter((color) => !(value as string[]).includes(color));
    }
    if (save) void autosave.commit(patch);
    else autosave.stage(patch);
  };

  const updateStyleProfile = (key: keyof StyleProfile, value: number, save = false) => {
    updateField('style_profile', {
      ...(autosave.current.current.style_profile || DEFAULT_STYLE_PROFILE),
      [key]: value,
    }, save);
  };

  const updateActiveHours = (key: 'active_start_hour' | 'active_end_hour', value: number) => {
    const current = autosave.current.current;
    const patch = {
      active_start_hour: current.active_start_hour ?? saved?.default_active_start_hour ?? 0,
      active_end_hour: current.active_end_hour ?? saved?.default_active_end_hour ?? 21,
      [key]: value,
    };
    autosave.stage(patch);
    if (patch.active_end_hour - patch.active_start_hour < 2) {
      autosave.cancelPending('active_start_hour', 'active_end_hour');
    } else {
      void autosave.commit(patch, { atomic: true });
    }
  };

  const changeStandingRules = (text: string) => {
    const valid = withinLimits(toRules(text.split('\n')));
    setStandingRulesError((previous) => previous && !valid);
    updateField('standing_rules', text.split('\n'), false);
    if (!valid) autosave.cancelPending('standing_rules');
  };

  const saveStandingRules = (text: string) => {
    if (!autosave.isStaged('standing_rules')) return;
    const rules = toRules(text.split('\n'));
    if (!withinLimits(rules)) {
      autosave.cancelPending('standing_rules');
      setStandingRulesError(true);
      return;
    }
    setStandingRulesError(false);
    updateField('standing_rules', rules);
  };

  const saveStagedField = <Key extends keyof Preferences>(key: Key) => {
    const value = autosave.current.current[key];
    if (autosave.isStaged(key) && value !== undefined) updateField(key, value);
  };

  // An invalid draft of another page stays there: it is neither sent nor reported here.
  useSaveOnLeave(autosave, () => {
    for (const key of autosave.draftKeys().filter(isShown)) {
      if (key === 'active_start_hour' || key === 'active_end_hour') continue;
      if (key === 'standing_rules') saveStandingRules((autosave.current.current.standing_rules || []).join('\n'));
      else saveStagedField(key);
    }
  });

  // An invalid draft is still in the editor when the person comes back.
  useEffect(() => {
    if (editsRules && isStaged('standing_rules') && !withinLimits(toRules(latest.current.standing_rules || []))) setStandingRulesError(true);
  }, [editsRules, isStaged, latest]);

  useEffect(() => {
    if (!editsRules) return;
    const warnBeforeLeaving = (event: MouseEvent) => {
      if (!autosave.isStaged('standing_rules') || withinLimits(toRules(autosave.current.current.standing_rules || []))) return;
      const link = (event.target as Element | null)?.closest('a[href]') as HTMLAnchorElement | null;
      if (!link || link.target === '_blank' || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const destination = new URL(link.href, window.location.href);
      if (destination.origin !== window.location.origin || destination.pathname === window.location.pathname) return;
      if (!window.confirm(t('confirmLeave'))) { event.preventDefault(); event.stopImmediatePropagation(); }
    };
    document.addEventListener('click', warnBeforeLeaving, true);
    return () => document.removeEventListener('click', warnBeforeLeaving, true);
  }, [autosave, editsRules, t]);

  const reset = () => autosave.reset(() => resetPreferences.mutateAsync(autosave.confirmed().preview_preferences!.rev));

  return {
    saved, values, isLoading: isLoading || isLoadingOwner,
    busy: autosave.busy,
    failed: autosave.failed.some(isShown) || (page === 'account' && autosave.resetFailed) || standingRulesError || activeHoursInvalid,
    commit: autosave.commit, updateField, updateStyleProfile, saveStagedField, reset,
    activeStart, activeEnd, activeHoursInvalid, updateActiveHours,
    standingRulesError, changeStandingRules, saveStandingRules,
  };
}

export type PreferenceFields = ReturnType<typeof usePreferenceFields>;
