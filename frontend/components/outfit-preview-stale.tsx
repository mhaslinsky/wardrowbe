'use client';

import { useTranslations } from 'next-intl';
import type { OutfitPreview } from '@/lib/hooks/use-outfit-preview';

/** Why a picture is out of date. */
export function StaleLines({ preview }: { preview: OutfitPreview }) {
  const t = useTranslations('outfits.preview');
  if (!preview.stale) return null;
  return (
    <div className="space-y-1 text-sm">
      {(preview.stale_reasons?.length ? preview.stale_reasons : ['unknown'] as const).map((reason) => (
        <p key={reason}>{t(reason === 'clothes' ? 'clothesChanged' : reason === 'person' ? 'personChanged' : reason === 'preferences' ? 'preferencesChanged' : 'changed')}</p>
      ))}
    </div>
  );
}
