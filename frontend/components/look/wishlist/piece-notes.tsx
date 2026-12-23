'use client';

import { useEffect, useRef, useState } from 'react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { ApiError } from '@/lib/api';
import { useConsideringChange, type ConsideringEntry } from '@/lib/hooks/use-considering';
import { readPieceDraft, usePieceDraft, writePieceDraft } from '@/lib/hooks/use-piece-draft';
import { cn } from '@/lib/utils';

const LONG_NOTE = 220;

export function PieceNotes({ entry }: { entry: ConsideringEntry }) {
  const t = useTranslations('wardrobe.considering.page');
  const common = useTranslations('common');
  const shared = useTranslations('wardrobe.considering');
  const change = useConsideringChange();
  const [draft, setDraft] = usePieceDraft(entry.item.id);
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => { here.current = false; };
  }, []);
  const [badLink, setBadLink] = useState(false);
  const [full, setFull] = useState(false);
  const long = (entry.item.notes?.length ?? 0) > LONG_NOTE;
  const refusedLink = change.error instanceof ApiError && change.error.status === 422;
  const error = badLink || refusedLink ? t('badLink') : change.error ? shared('failed') : null;

  return (
    <section className="space-y-1">
      <h2 className="text-label font-semibold uppercase text-muted-foreground">{t('note')}</h2>
      {draft && entry.state !== 'bought' ? (
        <form noValidate className="space-y-3" onSubmit={(event) => {
          event.preventDefault();
          if (change.isPending) return;
          change.reset();
          const id = entry.item.id;
          const sent = draft;
          const link = sent.link.trim();
          // Only what the person changed is sent, so an untouched field cannot undo another edit.
          const fields = {
            ...(sent.notes !== sent.base.notes && { notes: sent.notes.trim() || null }),
            ...(link !== sent.base.link && { source_url: link || null }),
          };
          const invalid = 'source_url' in fields && link !== '' && !/^https?:\/\/[^\s/]/i.test(link);
          setBadLink(invalid);
          if (invalid) return;
          if (!Object.keys(fields).length) { setDraft(null); return; }
          // The promise settles even after the page is left, unlike per-call callbacks.
          change.mutateAsync({ id, action: 'edit', fields }).then(() => {
            const now = readPieceDraft(id);
            if (!now) return;
            const unchanged = now.notes === sent.notes && now.link === sent.link;
            writePieceDraft(id, unchanged ? null : { ...now, base: { notes: sent.notes, link: sent.link } });
          }, () => {
            if (!here.current) toast.error(t('saveFailedLeft', { name: entry.item.name || shared('unnamed') }));
          });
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
              onClick={() => {
                change.reset();
                const saved = { notes: entry.item.notes ?? '', link: entry.source_url ?? '' };
                setDraft({ ...saved, base: saved });
              }}>
              {t('editNote')}
            </button>
          )}
        </>
      )}
    </section>
  );
}
