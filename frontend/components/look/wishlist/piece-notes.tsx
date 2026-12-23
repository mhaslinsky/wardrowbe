'use client';

import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { ApiError } from '@/lib/api';
import { useConsideringChange, type ConsideringEntry } from '@/lib/hooks/use-considering';
import { cn } from '@/lib/utils';

const LONG_NOTE = 220;

export function PieceNotes({ entry }: { entry: ConsideringEntry }) {
  const t = useTranslations('wardrobe.considering.page');
  const common = useTranslations('common');
  const shared = useTranslations('wardrobe.considering');
  const change = useConsideringChange();
  const [draft, setDraft] = useState<{ notes: string; link: string } | null>(null);
  const [badLink, setBadLink] = useState(false);
  const [full, setFull] = useState(false);
  const long = (entry.item.notes?.length ?? 0) > LONG_NOTE;
  const refusedLink = change.error instanceof ApiError && change.error.status === 422;
  const error = badLink || refusedLink ? t('badLink') : change.error ? shared('failed') : null;

  return (
    <section className="space-y-1">
      <h2 className="text-label font-semibold uppercase text-muted-foreground">{t('note')}</h2>
      {draft ? (
        <form noValidate className="space-y-3" onSubmit={(event) => {
          event.preventDefault();
          if (change.isPending) return;
          change.reset();
          const link = draft.link.trim();
          const invalid = link !== '' && !/^https?:\/\/[^\s/]/i.test(link);
          setBadLink(invalid);
          if (invalid) return;
          // Only what changed is sent, so an untouched field cannot undo an edit made elsewhere.
          change.mutate({ id: entry.item.id, action: 'edit', fields: {
            ...(draft.notes !== (entry.item.notes ?? '') && { notes: draft.notes.trim() || null }),
            ...(link !== (entry.source_url ?? '') && { source_url: link || null }),
          } }, { onSuccess: () => setDraft(null) });
        }}>
          <div>
            <Label htmlFor="piece-notes">{t('note')}</Label>
            <textarea id="piece-notes" className="min-h-24 w-full rounded-md border bg-background p-2" value={draft.notes}
              onChange={(event) => setDraft({ ...draft, notes: event.target.value })} />
          </div>
          <div>
            <Label htmlFor="piece-link">{t('link')}</Label>
            <Input id="piece-link" type="url" inputMode="url" maxLength={2000} value={draft.link}
              onChange={(event) => { setBadLink(false); setDraft({ ...draft, link: event.target.value }); }} />
          </div>
          {error && <p role="alert">{error}</p>}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" className="min-h-11" onClick={() => { setDraft(null); setBadLink(false); change.reset(); }}>{common('cancel')}</Button>
            <Button type="submit" className="min-h-11" disabled={change.isPending}>{common('save')}</Button>
          </div>
        </form>
      ) : (
        <>
          {entry.item.notes && <p className={cn('whitespace-pre-wrap break-words text-[18px]', long && !full && 'line-clamp-4')}>{entry.item.notes}</p>}
          {long && (
            <button type="button" aria-expanded={full} className="mr-6 min-h-11 text-label font-semibold uppercase underline" onClick={() => setFull(!full)}>
              {t(full ? 'shortNote' : 'fullNote')}
            </button>
          )}
          {entry.state !== 'bought' && (
            <button type="button" className="min-h-11 text-label font-semibold uppercase underline"
              onClick={() => { change.reset(); setDraft({ notes: entry.item.notes ?? '', link: entry.source_url ?? '' }); }}>
              {t('editNote')}
            </button>
          )}
        </>
      )}
    </section>
  );
}
