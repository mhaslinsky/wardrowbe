'use client';

import Link from 'next/link';
import { ArrowLeft } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { ScreenTitle } from '@/components/look/screen-title';
import { SETTINGS_ON_MORE } from '@/lib/places';
import { cn } from '@/lib/utils';

export interface Saves {
  isLoading?: boolean;
  busy: boolean;
  failed: boolean;
  /** Edits that wait for a save button. */
  unsaved?: boolean;
}

/** One page listed on More: the way back, the title, what became of the last save, and the parts. */
export function SettingsScreen({ place, saves = [], errors = {}, disabled = false, back = SETTINGS_ON_MORE, wide, children }: {
  /** Its row on More, by the key in the `nav` messages. */
  place: string;
  saves?: Saves[];
  errors?: Record<string, string>;
  disabled?: boolean;
  back?: string;
  /** Room for parts side by side on a computer. */
  wide?: boolean;
  children: React.ReactNode;
}) {
  const t = useTranslations('settings');
  const nav = useTranslations('nav');
  const common = useTranslations('common');
  const status = disabled || saves.some((save) => save.busy) ? 'saving' : saves.some((save) => save.failed) ? 'error' : saves.some((save) => save.unsaved) ? null : 'saved';
  const loading = saves.some((save) => save.isLoading);

  return (
    <div className={cn('mx-auto space-y-6', wide ? 'max-w-7xl' : 'max-w-2xl')}>
      {/* Stays in view, so that what became of a save is seen at the end of a long page too. */}
      <div className="sticky top-0 z-30 -mt-2 bg-background pt-[env(safe-area-inset-top)] lg:top-16 lg:pt-0">
        <div className="flex min-h-11 items-center">
          <Link href={back} aria-label={nav('backToMore')} className="-ml-3 flex h-11 w-11 shrink-0 items-center justify-center">
            <ArrowLeft aria-hidden="true" className="h-5 w-5" />
          </Link>
          <ScreenTitle titles={[{ label: nav(place) }]} />
          {saves.length > 0 && !loading && status && (
            <p role={status === 'error' ? 'alert' : 'status'} className={cn('ml-auto pl-3 text-label uppercase', status === 'error' ? 'text-destructive' : 'text-muted-foreground')}>
              {t(`autosave.${status}`)}
            </p>
          )}
        </div>
        {Object.entries(errors).map(([field, message]) => <p key={field} role="alert" className="text-sm text-destructive">{message}</p>)}
      </div>
      {loading ? <p role="status">{common('loading')}</p> : <fieldset disabled={disabled} className="grid min-w-0 gap-8">{children}</fieldset>}
    </div>
  );
}
