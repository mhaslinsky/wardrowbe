'use client';

import { useState, type ComponentProps } from 'react';
import Image from 'next/image';
import { useTranslations } from 'next-intl';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { WashingSettings } from '@/components/washing-settings';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { api, ApiError } from '@/lib/api';
import { garmentImageUrl } from '@/lib/garment-image';
import { invalidateOutfitCaches } from '@/lib/hooks/cache-invalidation';
import { queryKeys } from '@/lib/hooks/query-keys';
import { useItem } from '@/lib/hooks/use-items';
import { useOutfit } from '@/lib/hooks/use-outfits';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { Preferences } from '@/lib/types';

interface RegroupResult {
  outfit_id: string | null;
  item_ids: string[];
  made_of: { id: string; name: string | null; item_ids: string[] }[];
  wears_moved_in: { from_outfit_id: string }[];
}

const LOSSES = ['ratings', 'notes', 'never_marks', 'family_ratings', 'same_day_wears'] as const;

interface RegroupReport {
  token: string;
  results: RegroupResult[];
  lost: Record<(typeof LOSSES)[number], unknown[]>;
}

type Switches = Record<string, boolean>;

function Piece({ itemId }: { itemId: string }) {
  const typeLabel = useTypeLabel();
  const { data: item } = useItem(itemId);
  const url = garmentImageUrl(item, 'small');
  if (!item) return <div className="h-12 w-12 rounded-md bg-muted" />;
  const label = item.name || typeLabel(item.type);
  return (
    <div className="relative h-12 w-12 overflow-hidden rounded-md border bg-muted text-xs">
      {url ? <Image src={url} alt={label} fill className="object-contain" sizes="48px" /> : label}
    </div>
  );
}

function Pieces({ name, itemIds }: { name: string | null; itemIds: string[] }) {
  return (
    <div className="space-y-1">
      {name && <p className="text-sm font-medium">{name}</p>}
      <div className="flex flex-wrap gap-1">
        {itemIds.map((itemId) => <Piece key={itemId} itemId={itemId} />)}
      </div>
    </div>
  );
}

function SourceName({ outfitId }: { outfitId: string }) {
  const { data: outfit } = useOutfit(outfitId);
  return outfit?.name ? <p className="text-sm font-medium">{outfit.name}</p> : null;
}

function Results({ results }: { results: RegroupResult[] }) {
  const t = useTranslations('settings');
  return (
    <ul className="space-y-3">
      {results.map((result, index) => {
        // New outfits have no ID in a preview, so the row is known by its place.
        const combined = result.made_of.length + result.wears_moved_in.length > 1;
        return (
          <li key={index} className="space-y-2 rounded-md border p-3">
            <p className="text-xs text-muted-foreground">{t(combined ? 'counting.combined' : 'counting.split')}</p>
            {combined ? (
              result.made_of.map((outfit) => <Pieces key={outfit.id} name={outfit.name} itemIds={outfit.item_ids} />)
            ) : (
              <Pieces name={null} itemIds={result.item_ids} />
            )}
            {result.wears_moved_in
              .filter((moved) => !result.made_of.some((outfit) => outfit.id === moved.from_outfit_id))
              .map((moved) => <SourceName key={moved.from_outfit_id} outfitId={moved.from_outfit_id} />)}
          </li>
        );
      })}
    </ul>
  );
}

type Props = Omit<ComponentProps<typeof WashingSettings>, 'identityTypes' | 'onIdentityTypeChange' | 'children'> & {
  saved: Switches;
};

/** The washing card, where counting switches are staged, previewed and applied together. */
export function OutfitCountingSettings({ saved, ...washing }: Props) {
  const t = useTranslations('settings');
  const queryClient = useQueryClient();
  useSetTokenIfAvailable();
  const [staged, setStaged] = useState<Switches | null>(null);
  const [preview, setPreview] = useState<RegroupReport | null>(null);
  const [done, setDone] = useState<RegroupResult[] | null>(null);

  const putBack = () => {
    setStaged(null);
    setPreview(null);
  };

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.preferences });
    queryClient.invalidateQueries({ queryKey: queryKeys.learning.all });
    invalidateOutfitCaches(queryClient);
  };

  const failPreview = () => {
    putBack();
    toast.error(t('counting.failed'));
  };

  const failApply = (error: unknown) => {
    const status = error instanceof ApiError ? error.status : undefined;
    const code = error instanceof ApiError
      ? (error.data as { detail?: { error_code?: string } } | null)?.detail?.error_code
      : undefined;
    putBack();
    if (code === 'REGROUP_BUSY') toast.error(t('counting.busy'));
    else if (code === 'REGROUP_PLAN_CHANGED') toast.error(t('counting.changed'));
    else if (status === 422) toast.error(t('counting.failed'));
    else {
      // No clear refusal, so the server may have saved it: show what it holds now.
      refresh();
      toast.error(t('counting.unsure'));
    }
  };

  const apply = useMutation({
    mutationFn: ({ switches, token }: { switches: Switches; token: string }) =>
      api.post<RegroupReport>('/users/me/preferences/outfit-types/apply', { outfit_identity_types: switches, token }),
    onSuccess: (report, { switches }) => {
      queryClient.setQueryData<Preferences>(queryKeys.preferences, (previous) =>
        previous ? { ...previous, outfit_identity_types: switches } : previous);
      refresh();
      putBack();
      if (report.results.length) setDone(report.results);
      else toast.success(t('counting.saved'));
    },
    onError: failApply,
  });

  const ask = useMutation({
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
    const differs = Object.entries(switches).some(([type, counts]) => saved[type] !== counts);
    setStaged(differs ? switches : null);
  };

  return (
    <>
      <WashingSettings {...washing} identityTypes={staged ?? saved} onIdentityTypeChange={change} switchesLocked={busy}>
        {staged && (
          <div className="flex gap-2">
            <Button type="button" size="sm" disabled={busy} onClick={() => ask.mutate(staged)}>{t('counting.review')}</Button>
            <Button type="button" size="sm" variant="outline" disabled={busy} onClick={putBack}>{t('counting.cancel')}</Button>
          </div>
        )}
      </WashingSettings>

      {preview && staged && (
        <Dialog open onOpenChange={(open) => !open && !apply.isPending && putBack()}>
          <DialogContent className="max-h-[85vh] max-w-lg overflow-y-auto">
            <DialogHeader><DialogTitle>{t('counting.confirm')}</DialogTitle></DialogHeader>
            <Results results={preview.results} />
            {LOSSES.some((kind) => preview.lost[kind].length) && (
              <div className="text-sm">
                <p className="font-medium">{t('counting.cannotRestore')}</p>
                <ul className="list-disc pl-5">
                  {LOSSES.filter((kind) => preview.lost[kind].length).map((kind) => <li key={kind}>{t(`counting.lost.${kind}`)}</li>)}
                </ul>
              </div>
            )}
            <DialogFooter>
              <Button type="button" variant="outline" disabled={apply.isPending} onClick={putBack}>{t('counting.cancel')}</Button>
              <Button type="button" disabled={apply.isPending} onClick={() => apply.mutate({ switches: staged, token: preview.token })}>{t('counting.apply')}</Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}

      {done && (
        <Dialog open onOpenChange={(open) => !open && setDone(null)}>
          <DialogContent className="max-h-[85vh] max-w-lg overflow-y-auto">
            <DialogHeader><DialogTitle>{t('counting.done')}</DialogTitle></DialogHeader>
            <Results results={done} />
          </DialogContent>
        </Dialog>
      )}
    </>
  );
}
