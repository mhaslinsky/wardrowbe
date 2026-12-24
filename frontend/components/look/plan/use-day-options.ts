import { useEffect, useRef, useState } from 'react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { api, ApiError } from '@/lib/api';
import { useDaySuggestions, useGenerateDayOptions } from '@/lib/hooks/use-day-outfits';
import { usePreferences } from '@/lib/hooks/use-preferences';
import { useSuggestionsBetween } from '@/lib/hooks/use-wears';
import type { SuggestRequest } from '@/lib/types';

/** `more` fills the day; `new` passes over its open options first, never over a plan. */
export type Asking = 'more' | 'new';

// What the server counts towards the day's options, and so what a new request has to pass over first.
const isOption = ({ origin }: { origin: string }) => ['scheduled', 'on_demand', 'external'].includes(origin);
const isPoorlyRated = (rating: number | null) => rating !== null && rating < 3;

async function passOver(suggestionIds: string[]) {
  await Promise.all(suggestionIds.map(async (id) => {
    try {
      await api.post(`/suggestions/${id}/skip`);
    } catch (error) {
      // Worn or dismissed in the meantime, so there is nothing left to pass over.
      if (!(error instanceof ApiError) || error.status !== 409) throw error;
    }
  }));
}

/** A day's open suggestions, whether it has all its options, and asking for others. */
export function useDayOptions(day: string, enabled: boolean) {
  const t = useTranslations('suggest');
  const words = useTranslations('outfits.day');
  const { data: preferences } = usePreferences();
  const suggestions = useDaySuggestions(day, enabled);
  const generate = useGenerateDayOptions({ toastsOwnErrors: true });
  const [asking, setAsking] = useState<Asking | null>(null);
  const [problem, setProblem] = useState({ day, text: '' });
  const sending = useRef(false);
  const shownDay = useRef(day);
  useEffect(() => {
    shownDay.current = day;
    return () => { shownDay.current = ''; };
  }, [day]);

  const open = enabled ? suggestions.data ?? [] : [];
  const plans = open.filter((look) => look.origin === 'manual');
  // The day's list leaves out an option that is also the plan, but the server still counts it.
  const everyRow = useSuggestionsBetween(day, day, plans.length > 0);
  const behindPlan = plans.length ? (everyRow.data ?? []).filter((row) =>
    isOption(row) && (row.status === 'suggested' || row.status === 'viewed')
    && plans.some((plan) => plan.outfit.id === row.outfit_id)) : [];
  const options = open.filter(isOption);
  const counted = options.filter((look) => !isPoorlyRated(look.outfit.rating)).length + behindPlan.length;

  // Each request is a paid AI call. The answer says whether the server took it.
  const ask = async (kind: Asking, request: SuggestRequest) => {
    if (sending.current) return false;
    sending.current = true;
    let taken = false;
    let failure = words('failed');
    const before = new Set(open.map((look) => look.suggestionId));
    setAsking(kind);
    setProblem({ day, text: '' });
    try {
      if (kind === 'new') await passOver([...options.map((look) => look.suggestionId), ...behindPlan.map((row) => row.id)]);
      failure = words('generateFailed');
      try {
        await generate.mutateAsync({ date: day, ...request });
      } catch (error) {
        // The line on the page says it all for AI that is off; other reasons, such as no location, come from the server.
        if (error instanceof Error && !(error instanceof ApiError && [401, 503].includes(error.status))) toast.error(error.message);
        throw error;
      }
      taken = true;
      if (shownDay.current !== day) return taken;
      // The answer has marked the day stale; this joins that read.
      const read = await suggestions.refetch({ cancelRefetch: false });
      if (read.isError) throw read.error;
      const listed = read.data ?? [];
      setProblem({ day, text: !listed.length ? t('noOpenSuggestions') : listed.every((look) => before.has(look.suggestionId)) ? t('nothingNew') : '' });
    } catch (error) {
      setProblem({ day, text: error instanceof ApiError && error.status === 503 ? t('aiOff') : failure });
      // Some may have been passed over already.
      if (shownDay.current === day) {
        void suggestions.refetch();
        if (plans.length) void everyRow.refetch();
      }
    } finally {
      sending.current = false;
      setAsking(null);
    }
    return taken;
  };

  return {
    suggestions,
    open,
    /** The newest plan; Build can leave earlier ones open. */
    planned: plans[0],
    hasOptions: options.length + behindPlan.length > 0,
    /** Nothing is added to a full day until its options are passed over. */
    full: counted >= (preferences?.options_per_day ?? 3),
    /** How full the day is could not be read. */
    countFailed: everyRow.isError,
    countAgain: () => void everyRow.refetch(),
    canAsk: enabled && !suggestions.isLoading && !suggestions.isError && !everyRow.isLoading && !everyRow.isError && !asking,
    ask,
    asking,
    problem: problem.day === day ? problem.text : '',
  };
}
