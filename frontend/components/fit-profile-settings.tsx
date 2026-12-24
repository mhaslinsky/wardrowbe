'use client';

import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { useFitProfile, useUpdateFitProfile, type FitProfile } from '@/lib/hooks/use-fit-profile';
import { FitEntryList } from '@/components/fit-entry-list';
import { FIELD, HEADING, SettingsRow, WORD_BUTTON } from '@/components/settings/rows';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import type { Saves } from '@/components/settings/settings-screen';
import { useScrollToHash } from '@/lib/hooks/use-scroll-to-hash';
import { cn } from '@/lib/utils';

const LEGEND = 'text-text font-semibold';

export function FitProfileSettings({ onSaves }: { onSaves?: (saves: Saves) => void }) {
  const t = useTranslations('settings.fitProfile');
  const common = useTranslations('common');
  const [draft, setDraft] = useState<FitProfile | null>(null);
  const part = useScrollToHash<HTMLElement>('fit-profile', draft !== null);
  const [dirty, setDirty] = useState(false);
  const query = useFitProfile();
  const update = useUpdateFitProfile();
  const pending = query.isFetching || update.isPending;
  const [error, setError] = useState<'failed' | 'conflict' | null>(null);
  useEffect(() => {
    if (query.data && !dirty) setDraft(query.data);
  }, [query.data, dirty]);
  const busy = update.isPending;
  const failed = error !== null;
  useEffect(() => { onSaves?.({ busy, failed, unsaved: dirty }); }, [onSaves, busy, failed, dirty]);
  const load = async () => {
    const result = await query.refetch();
    if (result.isSuccess) {
      setDraft(result.data); setDirty(false); setError(null);
    }
  };
  const notice = error ?? (query.isError ? 'failed' : null);
  function edit(profile: FitProfile) { setDraft(profile); setDirty(true); setError(null); }
  return <section id="fit-profile" ref={part} aria-labelledby="fit-profile-heading" className="scroll-mt-16 lg:scroll-mt-32" data-posthog-measurements>
    <h2 id="fit-profile-heading" className={cn(HEADING, 'pb-3')}>{t('title')}</h2>
      <form className="space-y-4" onSubmit={async (event) => {
        event.preventDefault();
        if (!draft) return;
        try {
          setDraft(await update.mutateAsync(draft));
          setDirty(false); setError(null);
        } catch (failure) {
          setError((failure as { status?: number }).status === 409 ? 'conflict' : 'failed');
        }
      }}>
        <fieldset disabled={pending} className="min-w-0 space-y-6">
          {draft && <>
            <FitEntryList
              key={`sizes-${draft.rev}`}
              title={t('brandSizes')}
              add={t('addBrand')}
              entries={draft.brand_sizes}
              blank={{ brand: '', line: '', size: '', note: '' }}
              detail="size"
              isRequired={(_entry, field) => field === 'brand' || field === 'size'}
              onChange={(entries) => edit({ ...draft, brand_sizes: entries })}
            />
            <FitEntryList
              key={`skips-${draft.rev}`}
              title={t('skipList')}
              add={t('addSkip')}
              entries={draft.skip_list}
              blank={{ brand: '', line: '', reason: '' }}
              detail="reason"
              isRequired={(entry, field) => field === 'reason' || (field === 'brand' && !entry.line.trim())}
              onChange={(entries) => edit({ ...draft, skip_list: entries })}
            />
            <fieldset className="min-w-0">
              <legend className={LEGEND}>{t('measurements')}</legend>
              {(['neck', 'sleeve', 'thigh'] as const).map((field) => <SettingsRow key={field} label={t(field)} htmlFor={`fit-${field}`}>
                <Input id={`fit-${field}`} className={cn(FIELD, 'w-28')} type="number" min="0.1" max="300" step="0.1" value={draft[field] ?? ''} onChange={(event) => edit({ ...draft, [field]: event.target.value === '' ? null : Number(event.target.value) })} />
              </SettingsRow>)}
            </fieldset>
            <label className="block border-b">
              <span className={LEGEND}>{t('referenceGarment')}</span>
              <textarea className="block w-full bg-transparent py-2 text-text" rows={3} maxLength={1000} value={draft.reference_garment} onChange={(event) => edit({ ...draft, reference_garment: event.target.value })} />
            </label>
            <Button type="submit" className="h-11 w-full sm:w-auto sm:px-10" disabled={!dirty}>{common('save')}</Button>
          </>}
          {pending && <p role="status">{common('loading')}</p>}
          {notice && <div className="space-y-2">
            <p role="alert" className="text-sm text-destructive">{t(notice)}</p>
            <button type="button" className={WORD_BUTTON} onClick={() => void load()}>{t('reload')}</button>
          </div>}
        </fieldset>
      </form>
  </section>;
}
