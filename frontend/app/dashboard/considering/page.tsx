'use client';

import { useRef, useState } from 'react';
import Link from 'next/link';
import * as Dialog from '@radix-ui/react-dialog';
import { useTranslations } from 'next-intl';
import { ApiError } from '@/lib/api';
import { BadDraftLink, combinedCount, DraftNotSaved, useConsidering, type ConsideringEntry } from '@/lib/hooks/use-considering';
import { TILE_GAP } from '@/components/look/list-grid';
import { WishlistHeader } from '@/components/look/wishlist/wishlist-header';
import { WishTile } from '@/components/look/wishlist/wish-tile';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { ConsideringSuggestionsAction } from '@/components/considering-suggestions-action';
import { ConsideringPreviewAction } from '@/components/considering-preview-action';
import { ConsideringBuyCheck } from '@/components/considering-buy-check';
import { buyCheckKey } from '@/lib/hooks/use-considering-buy-check';
import { Label } from '@/components/ui/label';
import { cn } from '@/lib/utils';

export default function ConsideringPage() {
  const t = useTranslations('wardrobe.considering');
  const common = useTranslations('common');
  const dialogOpener = useRef<HTMLButtonElement | null>(null);
  const header = useRef<HTMLDivElement | null>(null);
  const [state, setState] = useState<'considering' | 'passed'>('considering');
  const { shelf, change } = useConsidering(state);
  const wanted = useConsidering('considering').shelf.data?.length;
  const [dialog, setDialog] = useState<{ entry: ConsideringEntry; kind: 'edit' | 'passed' } | null>(null);
  const [name, setName] = useState('');
  const [price, setPrice] = useState('');
  const [currency, setCurrency] = useState('USD');
  const [size, setSize] = useState('');
  const [reason, setReason] = useState('');
  const [validation, setValidation] = useState<'invalid' | 'reasonRequired' | null>(null);
  const [boughtId, setBoughtId] = useState<string | null>(null);
  const combined = combinedCount(change.data?.combined);
  const busy = change.isPending;
  const refused = change.error instanceof ApiError && change.error.status === 409 ? change.error : null;
  const busyElsewhere = (refused?.data as { detail?: { error_code?: string } } | undefined)?.detail?.error_code === 'REGROUP_BUSY';
  const error = validation || (refused ? (busyElsewhere ? 'busy' : 'conflict') : change.error instanceof BadDraftLink ? 'page.badLink' : change.error instanceof DraftNotSaved ? 'draftNotSaved' : change.error ? 'failed' : null);
  function resetErrors() { change.reset(); setValidation(null); }
  function openDialog(entry: ConsideringEntry, kind: 'edit' | 'passed', opener: HTMLButtonElement) {
    dialogOpener.current = opener;
    resetErrors(); setBoughtId(null);
    setName(entry.item.name || ''); setPrice(entry.price ?? '');
    setCurrency(entry.currency); setSize(entry.planned_size || ''); setReason('');
    setDialog({ entry, kind });
  }
  return (
    <div className="space-y-4">
      <div ref={header}>
        <WishlistHeader count={wanted} passed={state === 'passed'} busy={busy} onTogglePassed={() => {
          resetErrors(); setBoughtId(null); setState(state === 'passed' ? 'considering' : 'passed');
        }} />
      </div>
      {error && !dialog && <p role="alert">{t(error)}</p>}
      {boughtId && <p role="status"><Link className="underline" href={`/dashboard/wardrobe?item=${boughtId}`}>{t('inWardrobe')}</Link></p>}
      {boughtId && combined > 0 && <p role="status">{t('combined', { count: combined })}</p>}
      {shelf.isLoading && <p role="status">{common('loading')}</p>}
      {shelf.isError && <p role="alert">{t('loadFailed')}</p>}
      {!shelf.isError && shelf.data?.length === 0 && <p className="py-8 text-center text-muted-foreground">{state === 'considering' ? t('empty') : t('emptyPassed')}</p>}
      <ul className={cn('-mx-4 grid grid-cols-2 items-start sm:-mx-6 lg:mx-0 lg:grid-cols-4 lg:gap-x-6 lg:gap-y-4', TILE_GAP)}>
        {shelf.data?.map((entry) => {
          const source = entry.source_url && /^https?:\/\//i.test(entry.source_url) ? entry.source_url : null;
          return <WishTile key={entry.item.id} entry={entry}>
              {source && <a className="flex min-h-11 items-center underline" href={source} target="_blank" rel="noopener noreferrer">{t('source')}</a>}
              {state === 'considering' && <ConsideringBuyCheck
                key={buyCheckKey(entry)}
                itemId={entry.item.id} itemName={entry.item.name || t('unnamed')} disabled={busy || entry.item.status !== 'ready'} />}
              <div className="flex flex-wrap gap-2">
              <Button variant="outline" disabled={busy} onClick={(event) => openDialog(entry, 'edit', event.currentTarget)}>{common('edit')}</Button>
              {state === 'considering' ? <>
                <ConsideringSuggestionsAction key={`${entry.item.id}:${entry.item.status}:${entry.item.is_archived}`} itemId={entry.item.id} disabled={busy || entry.item.status !== 'ready'} />
                <ConsideringPreviewAction itemId={entry.item.id} disabled={busy || entry.item.status !== 'ready'} />
                <Button disabled={busy} onClick={() => {
                  if (busy || !confirm(t('buyConfirm'))) return;
                  resetErrors(); setBoughtId(null);
                  change.mutate({ id: entry.item.id, action: 'bought' }, { onSuccess: () => setBoughtId(entry.item.id) });
                }}>{t('bought')}</Button>
                <Button variant="outline" disabled={busy} onClick={(event) => openDialog(entry, 'passed', event.currentTarget)}>{t('pass')}</Button>
              </> : <Button disabled={busy} onClick={() => {
                resetErrors(); change.mutate({ id: entry.item.id, action: 'restore' });
              }}>{t('restore')}</Button>}
              </div>
          </WishTile>;
        })}
      </ul>
      <Dialog.Root open={!!dialog} onOpenChange={(open) => { if (!open && !busy) { setDialog(null); resetErrors(); } }}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-photo-ink/60" />
          <Dialog.Content className="fixed left-1/2 top-1/2 z-50 max-h-[90dvh] w-[calc(100%-2rem)] max-w-lg -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-lg border bg-background p-6 shadow-lg" aria-describedby={undefined} onCloseAutoFocus={(event) => {
            event.preventDefault();
            const opener = dialogOpener.current;
            if (opener?.isConnected && !opener.disabled) opener.focus();
            else {
              const title = header.current?.querySelector('h1');
              if (title) { title.tabIndex = -1; title.focus(); }
            }
          }}>
            <Dialog.Title className="mb-4 text-lg font-semibold">{dialog?.kind === 'edit' ? common('edit') : t('pass')}</Dialog.Title>
            <form className="space-y-4" onSubmit={(event) => {
              event.preventDefault();
              if (!dialog || busy) return;
              resetErrors();
              if (dialog.kind === 'passed') {
                if (!reason.trim()) { setValidation('reasonRequired'); return; }
                change.mutate({ id: dialog.entry.item.id, action: 'passed', reason: reason.trim() }, { onSuccess: () => setDialog(null) });
              } else {
                if (!/^[A-Z]{3}$/.test(currency) || (price !== '' && (!/^\d+(\.\d{1,2})?$/.test(price) || Number(price) > 99999999.99))) {
                  setValidation('invalid'); return;
                }
                change.mutate({ id: dialog.entry.item.id, action: 'edit', fields: {
                  name: name.trim() || null, price: price === '' ? null : price, currency, planned_size: size.trim() || null,
                } }, { onSuccess: () => setDialog(null) });
              }
            }}>
              <fieldset disabled={busy} className="space-y-4" onChange={() => setValidation(null)}>
                {dialog?.kind === 'passed' ? <div>
                  <Label htmlFor="pass-reason">{t('reason')}</Label>
                  <textarea id="pass-reason" required maxLength={2000} className="min-h-24 w-full rounded-md border bg-background p-2" value={reason} onChange={(event) => setReason(event.target.value)} />
                </div> : <>
                  <div><Label htmlFor="shelf-name">{t('name')}</Label><Input id="shelf-name" maxLength={100} value={name} onChange={(event) => setName(event.target.value)} /></div>
                  <div className="grid grid-cols-2 gap-4">
                    <div><Label htmlFor="shelf-price">{t('price')}</Label><Input id="shelf-price" inputMode="decimal" value={price} onChange={(event) => setPrice(event.target.value)} /></div>
                    <div><Label htmlFor="shelf-currency">{t('currency')}</Label><Input id="shelf-currency" required maxLength={3} value={currency} onChange={(event) => setCurrency(event.target.value.toUpperCase())} /></div>
                  </div>
                  <div><Label htmlFor="shelf-size">{t('size')}</Label><Input id="shelf-size" maxLength={100} value={size} onChange={(event) => setSize(event.target.value)} /></div>
                </>}
                {error && <p role="alert">{t(error)}</p>}
                <div className="flex justify-end gap-2">
                  <Button type="button" variant="outline" onClick={() => { setDialog(null); resetErrors(); }}>{common('cancel')}</Button>
                  <Button type="submit">{common('save')}</Button>
                </div>
              </fieldset>
            </form>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
