'use client';

import type { Ref } from 'react';
import { useTranslations } from 'next-intl';
import { usePreferences } from '@/lib/hooks/use-preferences';
import { PREVIEW_POSES, type PreviewPose } from '@/lib/generated/preview-poses';

/** Blank and locked until the saved setting is known, so it never shows a pose nobody chose. */
export function PreviewPoseSelect({ id, value, onChange, className, selectRef }: {
  id: string;
  value?: PreviewPose;
  onChange: (pose: PreviewPose) => void;
  className: string;
  selectRef?: Ref<HTMLSelectElement>;
}) {
  const t = useTranslations('settings.previewPhoto.poses');
  return <select ref={selectRef} id={id} className={className} disabled={!value} value={value ?? ''} onChange={(event) => onChange(event.target.value as PreviewPose)}>
    {!value && <option value="" />}
    {PREVIEW_POSES.map((pose) => <option key={pose} value={pose}>{t(pose)}</option>)}
  </select>;
}

/** The pose for one redraw. It starts on the saved setting and leaves that unchanged. */
export function RedrawPose({ chosen, onChange, selectRef }: {
  chosen?: PreviewPose;
  onChange: (pose: PreviewPose) => void;
  selectRef: Ref<HTMLSelectElement>;
}) {
  const t = useTranslations('outfits.preview');
  const { data } = usePreferences();
  return <label className="block space-y-2" htmlFor="redraw-pose">
    <span>{t('pose')}</span>
    <PreviewPoseSelect id="redraw-pose" className="block min-h-11 w-full rounded border bg-background p-2"
      value={chosen ?? data?.preview_preferences?.pose} onChange={onChange} selectRef={selectRef} />
  </label>;
}
