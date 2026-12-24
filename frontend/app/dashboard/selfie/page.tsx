'use client';

import { useEffect, useRef, useState } from 'react';
import Image from 'next/image';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { Camera, Image as ImageIcon, Loader2, Plus } from 'lucide-react';
import { TILE_BUTTON } from '@/components/look/closet/piece-tile';
import { FreshOrWash } from '@/components/look/fresh-or-wash';
import { LIST_BLEED, listColumns } from '@/components/look/list-grid';
import { PlaceScreen } from '@/components/look/place-screen';
import { clothesClass, CUT_OUT, PiecePlate, Tile } from '@/components/look/tile';
import { HEADING, WORD_BUTTON } from '@/components/settings/rows';
import { ACCEPTED_IMAGE_INPUT } from '@/lib/image-types';
import { ApiError } from '@/lib/api';
import { useLoggedWear } from '@/lib/hooks/use-logged-wear';
import { useSelfieRecognition, useConfirmSelfie } from '@/lib/hooks/use-selfie';
import { useItems } from '@/lib/hooks/use-items';
import { ITEM_ROLE } from '@/lib/studio/canonical-order';
import { Button } from '@/components/ui/button';
import { garmentImageUrl } from '@/lib/garment-image';
import type { Item } from '@/lib/types';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { cn } from '@/lib/utils';

function WardrobeTile({ item, across, selected, onPick, children }: {
  item: Item;
  across: 2 | 3;
  selected?: boolean;
  onPick?: () => void;
  children?: React.ReactNode;
}) {
  const typeLabel = useTypeLabel();
  const image = garmentImageUrl(item, 'card');
  return (
    <Tile
      across={across}
      selected={selected}
      name={item.name || typeLabel(item.type)}
      onOpen={onPick}
      photo={
        <PiecePlate
          className="lg:aspect-square"
          onClick={onPick}
          fallback={item.name && item.type ? typeLabel(item.type) : null}
          picture={image && <Image src={image} alt="" fill className={cn(clothesClass(image), CUT_OUT, across === 3 && 'p-2')} sizes={`(min-width: 1024px) 20vw, ${across === 3 ? '33vw' : '50vw'}`} />}
        />
      }
    >
      {children}
    </Tile>
  );
}

export default function SelfiePage() {
  const t = useTranslations('selfie');
  const tc = useTranslations('common');
  const recognise = useSelfieRecognition();
  const confirm = useConfirmSelfie();
  const { wear, logged } = useLoggedWear('/dashboard/selfie');
  const [selected, setSelected] = useState<Item[]>([]);
  const [requestId, setRequestId] = useState<string | null>(null);
  const [wardrobePage, setWardrobePage] = useState(1);
  const [swapId, setSwapId] = useState<string | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const wardrobe = useItems({ is_archived: false }, wardrobePage);
  const locked = confirm.isPending || confirm.isSuccess;
  const busy = recognise.isPending || confirm.isPending;
  const cameraInputRef = useRef<HTMLInputElement>(null);
  const libraryInputRef = useRef<HTMLInputElement>(null);
  const changeSelection = (items: Item[]) => {
    setSelected(items);
    setRequestId(crypto.randomUUID());
    confirm.reset();
  };
  const [photo, setPhoto] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  useEffect(() => () => {
    if (preview) URL.revokeObjectURL(preview);
  }, [preview]);

  const choose = (next: File | null) => {
    setPhoto(next);
    setPreview(next ? URL.createObjectURL(next) : null);
    recognise.reset();
    confirm.reset();
    setSelected([]);
    setRequestId(null);
    setPickerOpen(false);
    setSwapId(null);
    if (next) recognise.mutate(next, {
      onSuccess: (result) => changeSelection(result.matches),
    });
  };

  const errorKeys: Record<number, string> = {
    400: 'invalidPhoto', 413: 'photoTooLarge', 429: 'rateLimit', 503: 'aiOff',
  };
  const errorText = recognise.error
    ? t(recognise.error instanceof ApiError ? (errorKeys[recognise.error.status] ?? 'aiError') : 'aiError')
    : null;
  const confirmDetail = confirm.error instanceof ApiError
    ? (confirm.error.data as { detail?: { error_code?: string; existing_ids?: string[] } })?.detail
    : undefined;
  const confirmCode = confirmDetail?.error_code;
  const loggedId = confirm.data?.id ?? (confirmCode === 'DAY_LOGGED' ? confirmDetail?.existing_ids?.[0] : undefined);
  const openPicker = (replacing: string | null) => {
    setSwapId(replacing);
    setWardrobePage(1);
    setPickerOpen(true);
  };
  const closePicker = () => {
    setPickerOpen(false);
    setSwapId(null);
  };
  const swapItem = selected.find((item) => item.id === swapId);
  const choices = (wardrobe.data?.items ?? []).filter((item) =>
    item.status === 'ready' && !selected.some((chosen) => chosen.id === item.id) &&
    (!swapItem || (ITEM_ROLE[item.type] ?? item.type) === (ITEM_ROLE[swapItem.type] ?? swapItem.type))
  );

  return (
    <PlaceScreen
      place="selfie"
      title={t('title')}
      form={
        <>
          <p className="pb-4 text-sm text-muted-foreground">{t('subtitle')} {!preview && t('pickHint')}</p>
          {preview && (
            // eslint-disable-next-line @next/next/no-img-element -- a local blob preview
            <img src={preview} alt={t('photoAlt')} className="-mx-4 mb-4 max-h-[60svh] w-[calc(100%+2rem)] max-w-none bg-muted object-contain sm:-mx-6 sm:w-[calc(100%+3rem)] lg:mx-0 lg:w-full" />
          )}
          <div className="border-t">
            {/* Android opens only the photo picker for an input without capture, so the camera gets its own input. */}
            {[
              { name: 'camera', label: t('takePhoto'), Icon: Camera, inputRef: cameraInputRef, capture: 'environment' as const },
              { name: 'library', label: t('choosePhoto'), Icon: ImageIcon, inputRef: libraryInputRef, capture: undefined },
            ].map(({ name, label, Icon, inputRef, capture }) => (
              <div key={name} className="border-b py-1">
                <button type="button" className={cn(WORD_BUTTON, 'w-full')} disabled={busy} onClick={() => inputRef.current?.click()}>
                  <Icon aria-hidden="true" className="h-4 w-4 shrink-0" />
                  {label}
                </button>
                <input
                  ref={inputRef}
                  type="file"
                  disabled={busy}
                  aria-label={label}
                  accept={ACCEPTED_IMAGE_INPUT}
                  capture={capture}
                  className="hidden"
                  onChange={(event) => {
                    choose(event.target.files?.[0] ?? null);
                    event.target.value = '';
                  }}
                />
              </div>
            ))}
          </div>
          {recognise.isPending && (
            <p role="status" className="flex items-center gap-2 pt-3 text-sm text-muted-foreground">
              <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />
              {t('working')}
            </p>
          )}
          {errorText && <p role="alert" className="pt-3 text-sm text-destructive">{errorText}</p>}
        </>
      }
    >
      {recognise.isSuccess && (
        <section>
          <h2 className={cn(HEADING, 'pb-2')}>{selected.length > 0 ? t('found', { count: selected.length }) : t('noneFound')}</h2>
          {selected.length > 0 && (
            <ul className={cn(listColumns(2), LIST_BLEED)}>
              {selected.map((item) => (
                <WardrobeTile key={item.id} item={item} across={2} selected={item.id === swapId}>
                  <div className="flex flex-wrap gap-x-4">
                    <button type="button" className={TILE_BUTTON} disabled={locked} aria-pressed={item.id === swapId} onClick={() => openPicker(item.id)}>{t('swap')}</button>
                    <button type="button" className={TILE_BUTTON} disabled={locked} onClick={() => {
                      if (item.id === swapId) closePicker();
                      changeSelection(selected.filter((chosen) => chosen.id !== item.id));
                    }}>{tc('remove')}</button>
                  </div>
                </WardrobeTile>
              ))}
            </ul>
          )}
          <div className="border-y py-1">
            <button type="button" className={cn(WORD_BUTTON, 'w-full')} disabled={locked} onClick={() => openPicker(null)}>
              <Plus aria-hidden="true" className="h-4 w-4" />
              {t('add')}
            </button>
          </div>
          {pickerOpen && !locked && (
            <div role="group" aria-label={t('wardrobe')} className="border-b">
              <div className="flex items-center justify-between gap-4">
                <h3 className={HEADING}>{t('wardrobe')}</h3>
                <button type="button" className={WORD_BUTTON} onClick={closePicker}>{tc('cancel')}</button>
              </div>
              {wardrobe.isLoading && <p role="status" className="py-3">{tc('loading')}</p>}
              {wardrobe.isError && <p role="alert" className="py-3 text-destructive">{t('wardrobeError')}</p>}
              <ul className={cn(listColumns(3), LIST_BLEED)}>
                {choices.map((item) => (
                  <WardrobeTile
                    key={item.id}
                    item={item}
                    across={3}
                    onPick={() => {
                      changeSelection(swapId ? selected.map((chosen) => chosen.id === swapId ? item : chosen) : [...selected, item]);
                      closePicker();
                    }}
                  />
                ))}
              </ul>
              {!wardrobe.isLoading && !wardrobe.isError && choices.length === 0 && <p className="py-3 text-muted-foreground">{t('noChoices')}</p>}
              <div className="flex justify-between gap-4">
                <button type="button" className={WORD_BUTTON} disabled={wardrobePage === 1 || wardrobe.isFetching} onClick={() => setWardrobePage(wardrobePage - 1)}>{tc('previous')}</button>
                <button type="button" className={cn(WORD_BUTTON, 'min-w-11 justify-end')} disabled={!wardrobe.data?.has_more || wardrobe.isFetching} onClick={() => setWardrobePage(wardrobePage + 1)}>{tc('next')}</button>
              </div>
            </div>
          )}
          <Button className="mt-4 h-11 w-full lg:w-auto lg:px-10" disabled={locked || !selected.length || !requestId} onClick={() => {
            if (requestId && photo) confirm.mutate({ request_id: requestId, item_ids: selected.map((item) => item.id), image: photo }, { onSuccess: (saved) => { if (saved.feedback?.worn_at) logged(saved, saved.feedback.worn_at); } });
          }}>{confirm.isPending ? t('logging') : t('confirm')}</Button>
          {confirm.isSuccess && <p role="status" className="pt-3 text-sm">{t('logged')}</p>}
          {confirm.isSuccess && <FreshOrWash wear={wear} className="pt-3" />}
          {confirm.isError && <p role="alert" className="pt-3 text-sm text-destructive">{t(confirmCode === 'DAY_LOGGED' ? 'dayLogged' : confirmCode === 'REQUEST_REUSED' ? 'requestReused' : confirmCode === 'CONFIRM_RESULT_DELETED' ? 'resultDeleted' : 'confirmError')}</p>}
          {loggedId && <Link href={`/dashboard/outfits/${loggedId}`} className={WORD_BUTTON}>{t('viewOutfit')}</Link>}
        </section>
      )}
    </PlaceScreen>
  );
}
