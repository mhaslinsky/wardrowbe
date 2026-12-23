'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { ArrowLeft } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { clothesClass } from '@/components/look/tile';
import { ConsideringBuyCheck } from '@/components/considering-buy-check';
import { ConsideringPreviewAction } from '@/components/considering-preview-action';
import { ConsideringSuggestionsAction } from '@/components/considering-suggestions-action';
import { FitEvidencePanel } from '@/components/look/wishlist/fit-evidence';
import { OwnedSimilar } from '@/components/look/wishlist/owned-similar';
import { PieceNotes } from '@/components/look/wishlist/piece-notes';
import { formatPrice, isCutOut } from '@/components/look/wishlist/wish-tile';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { ApiError } from '@/lib/api';
import { garmentImageUrl } from '@/lib/garment-image';
import { BadDraftLink, combinedCount, DraftNotSaved, useConsidering, useConsideringChange, useConsideringEntry, type ConsideringEntry } from '@/lib/hooks/use-considering';
import { buyCheckKey } from '@/lib/hooks/use-considering-buy-check';
import { useConsideringEvidence } from '@/lib/hooks/use-considering-evidence';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { cn } from '@/lib/utils';

const ACTION = 'min-h-14 whitespace-normal rounded-none text-label font-semibold uppercase';

function shopLink(url: string | null) {
  if (!url || !/^https?:\/\//i.test(url)) return null;
  try {
    return { url, host: new URL(url).hostname.replace(/^www\./, '') };
  } catch {
    return null;
  }
}

export default function ConsideringPiecePage() {
  const { id } = useParams<{ id: string }>();
  const t = useTranslations('wardrobe.considering');
  const common = useTranslations('common');
  const query = useConsideringEntry(id);
  const missing = query.error instanceof ApiError && [404, 422].includes(query.error.status);

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-6">
        <Link href="/dashboard/considering" className="inline-flex min-h-11 shrink-0 items-center gap-3 text-label font-semibold uppercase">
          <ArrowLeft aria-hidden className="h-5 w-5" />{t('title')}
        </Link>
        {query.data && !missing && <Siblings current={id} />}
      </div>
      {query.isLoading && <p role="status">{common('loading')}</p>}
      {query.isError && <p role="alert">{missing ? t('page.notFound') : t('loadFailed')}</p>}
      {query.data && !missing && <Piece key={id} entry={query.data} />}
    </div>
  );
}

function Siblings({ current }: { current: string }) {
  const t = useTranslations('wardrobe.considering');
  const { shelf } = useConsidering('considering');
  const entries = (shelf.data ?? []).filter((entry) => garmentImageUrl(entry.item, 'small'));
  if (!entries.some((entry) => entry.item.id !== current)) return null;
  return (
    <nav aria-label={t('title')} className="hidden min-w-0 gap-3 overflow-x-auto lg:flex">
      {entries.map((entry) => (
        <Link key={entry.item.id} href={`/dashboard/considering/${entry.item.id}`} aria-current={entry.item.id === current ? 'page' : undefined}
          className={cn('shrink-0 border-b-2 pb-1', entry.item.id === current ? 'border-highlight' : 'border-transparent')}>
          <img src={garmentImageUrl(entry.item, 'small')!} alt={entry.item.name || t('unnamed')} className="h-14 w-[68px] bg-photo-paper object-contain" />
        </Link>
      ))}
    </nav>
  );
}

function Piece({ entry }: { entry: ConsideringEntry }) {
  const t = useTranslations('wardrobe.considering');
  const common = useTranslations('common');
  const locale = useLocale();
  const typeLabel = useTypeLabel();
  const change = useConsideringChange();
  const [passing, setPassing] = useState(false);
  const [reason, setReason] = useState('');
  const [reasonMissing, setReasonMissing] = useState(false);
  const { item, state } = entry;
  const name = item.name || t('unnamed');
  const image = garmentImageUrl(item, 'detail');
  const cutOut = isCutOut(item);
  const source = shopLink(entry.source_url);
  const ready = item.status === 'ready' && !item.is_archived;
  const busy = change.isPending;
  const evidence = useConsideringEvidence(item.id, state === 'considering' && ready);
  const combined = combinedCount(change.data?.combined);
  const refused = change.error instanceof ApiError && change.error.status === 409 ? change.error : null;
  const busyElsewhere = (refused?.data as { detail?: { error_code?: string } } | undefined)?.detail?.error_code === 'REGROUP_BUSY';
  const error = reasonMissing ? 'reasonRequired' : refused ? (busyElsewhere ? 'busy' : 'conflict') : change.error instanceof BadDraftLink ? 'page.badLink' : change.error instanceof DraftNotSaved ? 'draftNotSaved' : change.error ? 'failed' : null;

  function closePass() {
    setPassing(false); setReasonMissing(false);
  }

  return (
    <>
      <div className="-mx-4 grid gap-4 sm:-mx-6 lg:mx-0 lg:grid-cols-2 lg:grid-rows-[auto_1fr] lg:gap-x-14 lg:gap-y-6">
        <div className={cn('relative aspect-[9/5] self-start max-lg:aspect-square', cutOut || !image ? 'bg-plate' : 'bg-photo-paper')}>
          {image ? (
            <img src={image} alt={name} className={cn('absolute inset-0 h-full w-full object-contain', cutOut && [clothesClass(image), 'p-4 mix-blend-multiply'])} />
          ) : item.type && item.type !== 'unknown' && (
            <div className="flex h-full items-center justify-center text-plate-foreground">{typeLabel(item.type)}</div>
          )}
        </div>

        <div className="min-w-0 space-y-4 px-4 lg:col-start-2 lg:row-span-2 lg:row-start-1 lg:px-0">
          <div>
            {item.brand && <p className="text-label font-semibold uppercase text-muted-foreground">{item.brand}</p>}
            <h1 className="break-words text-[28px] font-semibold leading-tight lg:text-[32px]">{name}</h1>
            {entry.price !== null && <p className="text-[36px] lg:text-[44px]">{formatPrice(entry.price, entry.currency, locale)}</p>}
          </div>
          {state !== 'considering' && (
            <div role="status">
              <p className="font-semibold text-highlight">{state === 'bought' ? t('page.boughtState') : t('page.passedState')}</p>
              {state === 'passed' && entry.passed_reason && <p className="whitespace-pre-wrap break-words">{entry.passed_reason}</p>}
              {state === 'bought' && combined > 0 && <p>{t('combined', { count: combined })}</p>}
            </div>
          )}
          <PieceNotes entry={entry} />
          {state === 'considering' && (
            <div className="[&_button]:min-h-11">
              <ConsideringBuyCheck key={buyCheckKey(entry)}
                itemId={item.id} itemName={name} disabled={busy || !ready} />
            </div>
          )}
          {state === 'considering' && ready && <FitEvidencePanel itemId={item.id} evidence={evidence.data} failed={evidence.isError} />}
          {entry.planned_size && (
            <section>
              <h2 className="text-label font-semibold uppercase text-muted-foreground">{t('size')}</h2>
              <p className="break-words">{entry.planned_size}</p>
            </section>
          )}
          {error && !passing && <p role="alert">{t(error)}</p>}
          <div className="flex flex-wrap">
            {state === 'considering' && <>
              <Button variant="outline" className={cn(ACTION, 'flex-1')} disabled={busy} onClick={() => { change.reset(); setPassing(true); }}>{t('pass')}</Button>
              <Button variant="outline" className={cn(ACTION, 'flex-1')} disabled={busy} onClick={() => {
                if (busy || !confirm(t('buyConfirm'))) return;
                change.reset();
                change.mutate({ id: item.id, action: 'bought' });
              }}>{t('bought')}</Button>
            </>}
            {state === 'passed' && (
              <Button variant="outline" className={cn(ACTION, 'flex-1')} disabled={busy} onClick={() => {
                change.reset();
                change.mutate({ id: item.id, action: 'restore' });
              }}>{t('restore')}</Button>
            )}
            {state === 'bought' && (
              <Button asChild variant="outline" className={cn(ACTION, 'flex-1')}>
                <Link href={`/dashboard/wardrobe?item=${item.id}`}>{t('inWardrobe')}</Link>
              </Button>
            )}
            {source && (
              <Button asChild className={cn(ACTION, 'basis-full break-words sm:flex-[2] sm:basis-0')}>
                <a href={source.url} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer">{t('page.openShop', { host: source.host })}</a>
              </Button>
            )}
          </div>
          {state === 'considering' && (
            <div className="flex flex-wrap gap-2 [&_button]:h-auto [&_button]:min-h-11 [&_button]:whitespace-normal">
              <ConsideringSuggestionsAction key={`${item.id}:${item.status}:${item.is_archived}`} itemId={item.id} disabled={busy || item.status !== 'ready'} />
              <ConsideringPreviewAction itemId={item.id} disabled={busy || item.status !== 'ready'} />
            </div>
          )}
        </div>

        {state === 'considering' && ready && <OwnedSimilar evidence={evidence.data} />}
      </div>

      <Dialog open={passing} onOpenChange={(open) => { if (!open && !busy) closePass(); }}>
        <DialogContent aria-describedby={undefined}>
          <DialogTitle>{t('pass')}</DialogTitle>
          <form className="space-y-4" noValidate onSubmit={(event) => {
            event.preventDefault();
            if (busy) return;
            change.reset();
            if (!reason.trim()) { setReasonMissing(true); return; }
            change.mutate({ id: item.id, action: 'passed', reason: reason.trim() }, { onSuccess: closePass });
          }}>
            <div>
              <Label htmlFor="pass-reason">{t('reason')}</Label>
              <textarea id="pass-reason" required maxLength={2000} className="min-h-24 w-full rounded-md border bg-background p-2"
                value={reason} onChange={(event) => { setReasonMissing(false); setReason(event.target.value); }} />
            </div>
            {error && <p role="alert">{t(error)}</p>}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" className="min-h-11" disabled={busy} onClick={closePass}>{common('cancel')}</Button>
              <Button type="submit" className="min-h-11" disabled={busy}>{common('save')}</Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}
