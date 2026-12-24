'use client';

import { useEffect, useState, useSyncExternalStore, type ComponentProps } from 'react';
import Image from 'next/image';
import { useLocale, useTranslations } from 'next-intl';
import { useMutation, useQueries, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { countsByDefault, WashingSettings } from '@/components/washing-settings';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { api, ApiError } from '@/lib/api';
import { garmentImageUrl } from '@/lib/garment-image';
import { invalidateOutfitViews } from '@/lib/hooks/cache-invalidation';
import { queryKeys } from '@/lib/hooks/query-keys';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { Item, Preferences } from '@/lib/types';
import { formatShortDate } from '@/lib/utils';

interface RegroupResult {
  outfit_id: string | null;
  item_ids: string[];
  occasion: string;
  rating: number | null;
  never_at: string | null;
  made_of: { id: string; name: string | null; item_ids: string[] }[];
  wears_moved_in: { from_outfit_id: string; wear_ids: string[] }[];
}

const LOSSES = ['ratings', 'notes', 'never_marks', 'family_ratings', 'same_day_wears'] as const;

interface SharedDay {
  outfit_id: string | null;
  item_ids: string[];
  date: string;
}

interface RegroupReport {
  token: string;
  results: RegroupResult[];
  lost: {
    ratings: { outfit_id: string; rating: number }[];
    notes: { outfit_id: string; notes: string }[];
    never_marks: string[];
    family_ratings: { outfit_id: string; user_id: string; rating: number }[];
    same_day_wears: SharedDay[];
    gained_ratings: { outfit_id: string; rating: number }[];
    gained_never_marks: string[];
  };
}

type Switches = Record<string, boolean>;

interface Lookups {
  items: Map<string, Item>;
  outfits: Map<string, Outfit>;
  // Every picture has arrived or failed, so what is shown will not change under a tap.
  settled: boolean;
}

/** A source that no held outfit names is looked up for its name, or else its pieces. */
function movedSources({ made_of, wears_moved_in }: RegroupResult): string[] {
  return wears_moved_in
    .map((moved) => moved.from_outfit_id)
    .filter((id) => !made_of.some((outfit) => outfit.id === id));
}

function useLookups(report: RegroupReport): Lookups {
  const outfitIds = Array.from(new Set(report.results.flatMap(movedSources)));
  const outfitQueries = useQueries({
    queries: outfitIds.map((id) => ({
      // Not the outfit's own key: a refresh after Apply would ask for an ID that may be merged.
      queryKey: queryKeys.regroupSource(report.token, id),
      queryFn: () => api.get<Outfit>(`/outfits/${id}`),
      meta: { toastsOwnErrors: true },
    })),
  });
  const outfits = new Map(outfitQueries.flatMap((query, index) => (query.data ? [[outfitIds[index], query.data] as const] : [])));
  const itemIds = Array.from(new Set([
    ...report.results.flatMap((result) => [...result.item_ids, ...result.made_of.flatMap((outfit) => outfit.item_ids)]),
    ...report.lost.same_day_wears.flatMap((day) => day.item_ids),
    ...Array.from(outfits.values()).flatMap((outfit) => outfit.items.map((item) => item.id)),
  ]));
  const itemQueries = useQueries({
    queries: itemIds.map((id) => ({
      queryKey: queryKeys.item(id),
      queryFn: () => api.get<Item>(`/items/${id}`),
      meta: { toastsOwnErrors: true },
    })),
  });
  const items = new Map(itemQueries.flatMap((query, index) => (query.data ? [[itemIds[index], query.data] as const] : [])));
  return { items, outfits, settled: [...outfitQueries, ...itemQueries].every((query) => !query.isPending) };
}

function Pieces({ name, itemIds, lookups }: { name?: string | null; itemIds: string[]; lookups: Lookups }) {
  const typeLabel = useTypeLabel();
  return (
    <div className="space-y-1">
      {name && <p className="text-sm font-medium">{name}</p>}
      <div className="flex flex-wrap gap-1">
        {itemIds.map((itemId) => {
          const item = lookups.items.get(itemId);
          if (!item) return <div key={itemId} className="h-12 w-12 rounded-md bg-muted" />;
          const url = garmentImageUrl(item, 'small');
          const label = item.name || typeLabel(item.type);
          return (
            <div key={itemId} className="relative h-12 w-12 overflow-hidden rounded-md border bg-muted text-xs">
              {url ? <Image src={url} alt={label} fill className="object-contain" sizes="48px" /> : label}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function Results({ report, lookups, applied }: { report: RegroupReport; lookups: Lookups; applied?: boolean }) {
  const translate = useTranslations('settings');
  return (
    <ul className="space-y-3">
      {report.results.map((result, index) => {
        // New outfits have no ID in a preview, so the row is known by its place.
        const combined = result.made_of.length + result.wears_moved_in.length > 1;
        const gainsNever = !!result.outfit_id && report.lost.gained_never_marks.includes(result.outfit_id);
        return (
          <li key={index} className="space-y-2 rounded-md border p-3">
            <p className="text-xs font-medium">{translate(combined ? 'counting.combined' : 'counting.split')}</p>
            {gainsNever && (
              <p className="text-sm font-medium text-destructive">{translate(applied ? 'counting.markedNever' : 'counting.willBeNever')}</p>
            )}
            <Pieces itemIds={result.item_ids} lookups={lookups} />
            <div className="space-y-2 border-l pl-3">
              <p className="text-xs text-muted-foreground">{translate('counting.madeOf')}</p>
              {result.made_of.map((outfit) => (
                <Pieces key={outfit.id} name={outfit.name} itemIds={outfit.item_ids} lookups={lookups} />
              ))}
              {movedSources(result).map((id) => {
                const source = lookups.outfits.get(id);
                if (!source) return <div key={id} className="h-12 w-12 rounded-md bg-muted" />;
                return source.name
                  ? <p key={id} className="text-sm font-medium">{source.name}</p>
                  : <Pieces key={id} itemIds={source.items.map((item) => item.id)} lookups={lookups} />;
              })}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function ConfirmDialog({ report, applying, onApply, onCancel }: {
  report: RegroupReport;
  applying: boolean;
  onApply: (lookups: Lookups) => void;
  onCancel: () => void;
}) {
  const translate = useTranslations('settings');
  const lookups = useLookups(report);
  const losses = LOSSES.filter((kind) => report.lost[kind].length);
  return (
    <Dialog open onOpenChange={(open) => !open && !applying && onCancel()}>
      <DialogContent className="max-h-[85vh] max-w-lg overflow-y-auto">
        <DialogHeader><DialogTitle>{translate('counting.confirm')}</DialogTitle></DialogHeader>
        <Results report={report} lookups={lookups} />
        {losses.length > 0 && (
          <div className="text-sm">
            <p className="font-medium">{translate('counting.cannotRestore')}</p>
            <ul className="list-disc pl-5">
              {losses.map((kind) => <li key={kind}>{translate(`counting.lost.${kind}`)}</li>)}
            </ul>
          </div>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" disabled={applying} onClick={onCancel}>{translate('counting.cancel')}</Button>
          <Button type="button" disabled={applying || !lookups.settled} onClick={() => onApply(lookups)}>{translate('counting.apply')}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// Drawn from what the preview looked up, so no outfit is asked for after it may be gone.
function ReportDialog({ report, lookups, onClose }: { report: RegroupReport; lookups: Lookups; onClose: () => void }) {
  const translate = useTranslations('settings');
  const locale = useLocale();
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[85vh] max-w-lg overflow-y-auto">
        <DialogHeader><DialogTitle>{translate('counting.done')}</DialogTitle></DialogHeader>
        <Results report={report} lookups={lookups} applied />
        {report.lost.same_day_wears.length > 0 && (
          <div className="space-y-2">
            <p className="text-sm font-medium">{translate('counting.sameDay')}</p>
            {report.lost.same_day_wears.map((day, index) => (
              <Pieces key={index} name={formatShortDate(day.date, locale)} itemIds={day.item_ids} lookups={lookups} />
            ))}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** True from the moment preferences are marked out of date until they are fetched again. */
function usePreferencesOutOfDate(queryClient: QueryClient) {
  return useSyncExternalStore(
    (notify) => queryClient.getQueryCache().subscribe(notify),
    () => !!queryClient.getQueryState(queryKeys.preferences)?.isInvalidated,
    () => false,
  );
}

type Props = Omit<ComponentProps<typeof WashingSettings>, 'identityTypes' | 'onIdentityTypeChange' | 'switchesLocked' | 'children'> & {
  saved: Switches;
};

/** The washing list, where counting switches are staged, previewed and applied together. */
export function OutfitCountingSettings({ saved, ...washing }: Props) {
  const translate = useTranslations('settings');
  const queryClient = useQueryClient();
  useSetTokenIfAvailable();
  const [staged, setStaged] = useState<Switches | null>(null);
  const [preview, setPreview] = useState<RegroupReport | null>(null);
  const [done, setDone] = useState<RegroupReport | null>(null);
  const [seen, setSeen] = useState<Lookups | null>(null);
  const outOfDate = usePreferencesOutOfDate(queryClient);

  const putBack = () => {
    setStaged(null);
    setPreview(null);
  };

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.preferences });
    queryClient.invalidateQueries({ queryKey: queryKeys.learning.all });
    invalidateOutfitViews(queryClient);
    queryClient.invalidateQueries({ queryKey: queryKeys.analytics.all });
  };

  const failPreview = () => {
    putBack();
    toast.error(translate('counting.previewFailed'));
  };

  const failApply = (error: unknown) => {
    const status = error instanceof ApiError ? error.status : undefined;
    const code = error instanceof ApiError
      ? (error.data as { detail?: { error_code?: string } } | null)?.detail?.error_code
      : undefined;
    putBack();
    if (code === 'REGROUP_BUSY') toast.error(translate('counting.busy'));
    else if (code === 'REGROUP_PLAN_CHANGED') toast.error(translate('counting.changed'));
    else if (status === 422) toast.error(translate('counting.failed'));
    else {
      // No clear refusal, so the server may have saved it: show what it holds now.
      refresh();
      toast.error(translate('counting.unsure'));
    }
  };

  const apply = useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: ({ switches, token }: { switches: Switches; token: string }) =>
      api.post<RegroupReport>('/users/me/preferences/outfit-types/apply', { outfit_identity_types: switches, token }),
    onSuccess: (report, { switches }) => {
      queryClient.setQueryData<Preferences>(queryKeys.preferences, (previous) =>
        previous ? { ...previous, outfit_identity_types: switches } : previous);
      refresh();
      putBack();
      if (report.results.length) setDone(report);
      else toast.success(translate('counting.saved'));
    },
    onError: failApply,
  });

  const ask = useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (switches: Switches) =>
      api.post<RegroupReport>('/users/me/preferences/outfit-types/preview', { outfit_identity_types: switches }),
    onSuccess: (report, switches) => {
      if (report.results.length || LOSSES.some((kind) => report.lost[kind].length)) setPreview(report);
      else apply.mutate({ switches, token: report.token });
    },
    onError: failPreview,
  });

  const busy = ask.isPending || apply.isPending;
  const change = (switches: Switches) => {
    const differs = Object.entries(switches).some(([type, counts]) => counts !== (saved[type] ?? countsByDefault(type)));
    setStaged(differs ? switches : null);
  };

  useEffect(() => {
    if (!apply.isPending) return;
    const preventUnload = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener('beforeunload', preventUnload);
    return () => window.removeEventListener('beforeunload', preventUnload);
  }, [apply.isPending]);

  return (
    <>
      <WashingSettings {...washing} identityTypes={staged ?? saved} onIdentityTypeChange={change} switchesLocked={busy || outOfDate}>
        {staged && (
          <div className="sticky bottom-[var(--dock)] z-20 flex gap-2 border-t bg-background py-2">
            <Button type="button" className="h-11 flex-1" disabled={busy} onClick={() => ask.mutate(staged)}>{translate('counting.review')}</Button>
            <Button type="button" className="h-11 flex-1" variant="outline" disabled={busy} onClick={putBack}>{translate('counting.cancel')}</Button>
          </div>
        )}
      </WashingSettings>

      {preview && staged && (
        <ConfirmDialog
          report={preview}
          applying={apply.isPending}
          onApply={(lookups) => {
            setSeen(lookups);
            apply.mutate({ switches: staged, token: preview.token });
          }}
          onCancel={putBack}
        />
      )}
      {done && seen && <ReportDialog report={done} lookups={seen} onClose={() => setDone(null)} />}
    </>
  );
}
