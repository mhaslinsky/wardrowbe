'use client';

import { useEffect, useRef, useState } from 'react';
import { ACCEPTED_IMAGE_INPUT } from '@/lib/image-types';
import { useTranslations } from 'next-intl';
import { ApiError } from '@/lib/api';
import { usePreferences, useUpdatePreferences } from '@/lib/hooks/use-preferences';
import type { Preferences } from '@/lib/types';
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible';
import { SELECT_BOX, SettingsPart, SettingsRow, WORD_BUTTON } from '@/components/settings/rows';
import { Button } from '@/components/ui/button';
import { PhotoButton } from '@/components/photo-button';
import { cn } from '@/lib/utils';
import { previewAngles, type PreviewAngle, usePreviewPhoto } from '@/lib/hooks/use-outfit-preview';

export function PreviewPhotoSettings() {
  const t = useTranslations('settings.previewPhoto');
  const common = useTranslations('common');
  const { photos, loading, pending, error, save } = usePreviewPhoto();
  const [confirm, setConfirm] = useState<PreviewAngle | null>(null);
  const [open, setOpen] = useState(false);
  const [scrollPending, setScrollPending] = useState(false);
  const card = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const openFromHash = () => {
      if (window.location.hash === '#preview-photo') {
        setOpen(true);
        setScrollPending(true);
      }
    };
    openFromHash();
    window.addEventListener('hashchange', openFromHash);
    return () => window.removeEventListener('hashchange', openFromHash);
  }, []);
  useEffect(() => {
    if (!open || !scrollPending || loading) return;
    const images = Array.from(card.current?.querySelectorAll('img') ?? []);
    const alignCard = () => {
      card.current?.scrollIntoView({ block: 'start' });
      if (images.every((image) => image.complete)) setScrollPending(false);
    };
    for (const image of images) {
      image.addEventListener('load', alignCard);
      image.addEventListener('error', alignCard);
    }
    alignCard();
    return () => {
      for (const image of images) {
        image.removeEventListener('load', alignCard);
        image.removeEventListener('error', alignCard);
      }
    };
  }, [open, scrollPending, loading, photos]);
  const angleCount = previewAngles.filter((angle) => photos?.[angle]).length;
  return <div id="preview-photo" ref={card} className="min-w-0 scroll-mt-16 space-y-8 lg:scroll-mt-32">
    <Collapsible open={open} onOpenChange={setOpen}>
    <div className="flex min-h-14 items-center justify-between gap-4 border-y">
      <p className="text-text">{loading ? common('loading') : error ? t('failed') : t('anglesSet', { count: angleCount })}</p>
      <CollapsibleTrigger asChild>
        <button type="button" className={WORD_BUTTON} aria-expanded={open} aria-controls="preview-photo-content">{t(open ? 'hidePhotos' : 'showPhotos')}</button>
      </CollapsibleTrigger>
    </div>
    <CollapsibleContent>
    <div id="preview-photo-content" className="space-y-4 border-b py-4">
      <p className="text-sm text-muted-foreground">{t('guidance')}</p>
      <div className="grid gap-6 sm:grid-cols-3">
        {previewAngles.map((angle) => {
          const photo = photos?.[angle];
          const label = t(photo ? 'replaceAngle' : 'uploadAngle', { angle: t(angle) });
          return <fieldset key={angle} className="min-w-0 space-y-3">
            <legend className="text-text font-semibold">{t(angle)}</legend>
            {photo && <PhotoButton src={photo.image_url} alt={t(angle === 'front' ? 'title' : angle)} className="!mt-0 block">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={photo.medium_url || photo.image_url} alt={t(angle === 'front' ? 'title' : angle)} className="max-h-64 rounded-lg object-contain" />
            </PhotoButton>}
            <label className="block space-y-2 text-sm font-medium">
              <span>{label}</span>
              <input type="file" accept={ACCEPTED_IMAGE_INPUT} disabled={loading || pending}
                aria-label={label}
                className="block min-h-11 w-full text-sm file:mr-3 file:h-11 file:border-0 file:bg-secondary file:px-4 file:text-secondary-foreground" onChange={(event) => {
                  const file = event.target.files?.[0];
                  event.target.value = '';
                  if (file) { setConfirm(null); void save(file, angle); }
                }} />
            </label>
            {photo && confirm !== angle && <button type="button" className={cn(WORD_BUTTON, 'text-destructive')} disabled={pending} onClick={() => setConfirm(angle)}>{common('remove')}</button>}
            {confirm === angle && <div className="space-y-2">
              <p>{t(angle === 'front' ? 'confirm' : 'confirmAngle')}</p>
              <div className="flex gap-2">
                <Button variant="destructive" className="h-11" disabled={pending} onClick={async () => { if (await save(undefined, angle)) setConfirm(null); }}>{common('remove')}</Button>
                <Button variant="outline" className="h-11" disabled={pending} onClick={() => setConfirm(null)}>{common('cancel')}</Button>
              </div>
            </div>}
          </fieldset>;
        })}
      </div>
      {(loading || pending) && <p role="status">{common('loading')}</p>}
      {error && <p role="alert" className="text-destructive">{t('failed')}</p>}
    </div>
    </CollapsibleContent>
    </Collapsible>
    <PreviewPreferencesEditor />
  </div>;
}


function PreviewPreferencesEditor() {
  const t = useTranslations('settings.previewPhoto');
  const { data, refetch } = usePreferences({ followLearning: true });
  const update = useUpdatePreferences();
  const [base, setBase] = useState<Preferences['preview_preferences'] | null>(null);
  const [tuck, setTuck] = useState<Preferences['preview_preferences']['tuck']>('outfit');
  const [text, setText] = useState('');
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState<'saveConflict' | 'listChanged' | null>(null);
  useEffect(() => {
    if (data?.preview_preferences && !dirty) {
      setBase(data.preview_preferences);
      setTuck(data.preview_preferences.tuck);
      setText(data.preview_preferences.lines.join('\n'));
    }
  }, [data, dirty]);
  // A note can change the list during an edit: what this person did not touch follows the note.
  const catchUp = async (base: Preferences['preview_preferences'], lines: string[]) => {
    const latest = (await refetch()).data?.preview_preferences;
    if (!latest) return false;
    const merged = [
      ...lines.filter((line) => !base.lines.includes(line) || latest.lines.includes(line)),
      ...latest.lines.filter((line) => !base.lines.includes(line) && !lines.includes(line)),
    ];
    const mergedTuck = tuck === base.tuck ? latest.tuck : tuck;
    setBase(latest);
    if (merged.join('\n') === lines.join('\n') && mergedTuck === tuck) return false;
    setText(merged.join('\n')); setTuck(mergedTuck);
    return true;
  };
  const learning = data?.preview_preferences?.learning;
  if (!base) return null;
  return <SettingsPart><fieldset className="min-w-0" disabled={update.isPending}>
    <SettingsRow label={t('shirts')} htmlFor="preview-shirts">
      <select id="preview-shirts" className={SELECT_BOX} value={tuck} onChange={(event) => {
        setTuck(event.target.value as typeof tuck); setDirty(true);
      }}>
        {(['outfit', 'untucked', 'tucked'] as const).map((value) => <option key={value} value={value}>{t(value)}</option>)}
      </select>
    </SettingsRow>
    <SettingsRow wide label={t('preferences')} htmlFor="preview-lines">
      <textarea id="preview-lines" aria-describedby="preview-limits" className="block w-full bg-transparent py-2 text-text" rows={4} value={text}
        onChange={(event) => { setText(event.target.value); setDirty(true); }} />
    </SettingsRow>
    {learning?.failed ? <p role="status" className="pt-3 text-sm text-destructive">{t('learnFailed')}</p>
      : typeof learning?.added === 'number' && <p role="status" className="pt-3 text-sm text-text">{t('learned', { count: learning.added })}</p>}
    <p id="preview-limits" className="py-3 text-sm text-muted-foreground">{t('limits')}</p>
    <Button className="h-11 w-full sm:w-auto sm:px-10" disabled={!dirty} onClick={async () => {
      const lines = text.split('\n').map((line) => line.trim()).filter(Boolean);
      if (lines.length > 10 || lines.some((line) => line.length > 120)) { setError('saveConflict'); return; }
      try {
        const saved = await update.mutateAsync({ preview_preferences: { lines, tuck, rev: base.rev } });
        setBase(saved.preview_preferences); setTuck(saved.preview_preferences.tuck); setText(saved.preview_preferences.lines.join('\n'));
        setDirty(false); setError(null);
      } catch (failure) {
        const changed = failure instanceof ApiError && failure.status === 409 && await catchUp(base, lines);
        setError(changed ? 'listChanged' : 'saveConflict');
      }
    }}>{t('savePreferences')}</Button>
    {error && <p role="alert" className="text-sm text-destructive">{t(error)}</p>}
  </fieldset></SettingsPart>;
}
