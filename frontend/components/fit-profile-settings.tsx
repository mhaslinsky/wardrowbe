'use client';

import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { useFitProfile, useUpdateFitProfile, type FitProfile } from '@/lib/hooks/use-fit-profile';
import { FIELD, HEADING, SettingsRow, WIDE_FIELD, WORD_BUTTON } from '@/components/settings/rows';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import type { Saves } from '@/components/settings/settings-screen';
import { useScrollToHash } from '@/lib/hooks/use-scroll-to-hash';
import { cn } from '@/lib/utils';

const LEGEND = 'text-text font-semibold';
const ENTRY = 'grid gap-x-4 sm:grid-cols-2';
const ENTRY_FIELD = 'block border-b pt-2';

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
            <fieldset className="min-w-0 border-b">
              <legend className={LEGEND}>{t('brandSizes')}</legend>
              {draft.brand_sizes.map((row, index) => <div key={index} className={ENTRY}>
                {(['brand', 'line', 'size', 'note'] as const).map((field) => <label key={field} className={ENTRY_FIELD}>
                  <span className="text-sm text-muted-foreground">{t(field)}</span>
                  <Input className={WIDE_FIELD} required={field === 'brand' || field === 'size'} maxLength={300} value={row[field]} onChange={(event) => edit({ ...draft, brand_sizes: draft.brand_sizes.map((entry, position) => position === index ? { ...entry, [field]: event.target.value } : entry) })} />
                </label>)}
                <button type="button" className={cn(WORD_BUTTON, 'col-span-full justify-self-start text-destructive')} onClick={() => edit({ ...draft, brand_sizes: draft.brand_sizes.filter((_, position) => position !== index) })}>{common('remove')}</button>
              </div>)}
              <button type="button" className={WORD_BUTTON} disabled={draft.brand_sizes.length >= 100} onClick={() => edit({ ...draft, brand_sizes: [...draft.brand_sizes, { brand: '', line: '', size: '', note: '' }] })}>{t('addBrand')}</button>
            </fieldset>
            <fieldset className="min-w-0 border-b">
              <legend className={LEGEND}>{t('skipList')}</legend>
              {draft.skip_list.map((row, index) => <div key={index} className={ENTRY}>
                {(['brand', 'line', 'reason'] as const).map((field) => <label key={field} className={ENTRY_FIELD}>
                  <span className="text-sm text-muted-foreground">{t(field)}</span>
                  <Input className={WIDE_FIELD} required={field === 'reason' || (field === 'brand' && !row.line.trim())} maxLength={300} value={row[field]} onChange={(event) => edit({ ...draft, skip_list: draft.skip_list.map((entry, position) => position === index ? { ...entry, [field]: event.target.value } : entry) })} />
                </label>)}
                <button type="button" className={cn(WORD_BUTTON, 'col-span-full justify-self-start text-destructive')} onClick={() => edit({ ...draft, skip_list: draft.skip_list.filter((_, position) => position !== index) })}>{common('remove')}</button>
              </div>)}
              <button type="button" className={WORD_BUTTON} disabled={draft.skip_list.length >= 100} onClick={() => edit({ ...draft, skip_list: [...draft.skip_list, { brand: '', line: '', reason: '' }] })}>{t('addSkip')}</button>
            </fieldset>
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
