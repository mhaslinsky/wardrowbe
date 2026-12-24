'use client';

import { useRef, useState } from 'react';
import { useTranslations } from 'next-intl';
import { LookSection } from '@/components/look/inspiration/look-section';
import { PlaceScreen } from '@/components/look/place-screen';
import { Button } from '@/components/ui/button';
import { useInspiration } from '@/lib/hooks/use-inspiration';
import { ApiError } from '@/lib/api';

const ACCEPTED_INSPIRATION_INPUT = '.jpg,.jpeg,.png,.webp';

const errorKeys: Record<number, string> = {
  413: 'photoTooLarge', 415: 'invalidPhoto', 422: 'checkPhotoAndLocation',
  429: 'rateLimit', 503: 'unavailable',
};

export default function InspirationPage() {
  const t = useTranslations('inspiration');
  const common = useTranslations('common');
  const { looks, create, remove } = useInspiration();
  const [file, setFile] = useState<File | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const error = create.error || remove.error || looks.error;
  const requestErrorKey = error instanceof ApiError ? errorKeys[error.status] : undefined;
  const errorKey = validationError ?? (error ? requestErrorKey ?? 'error' : null);
  return (
    <PlaceScreen
      place="inspiration"
      title={t('title')}
      form={
        <>
          <p className="pb-4 text-sm text-muted-foreground">{t('description')}</p>
          <form className="space-y-4" onSubmit={(event) => {
            event.preventDefault();
            if (!file || create.isPending || remove.isPending || create.isSuccess) return;
            remove.reset();
            create.mutate(file, { onSuccess: () => {
              setFile(null);
              if (inputRef.current) inputRef.current.value = '';
            } });
          }}>
            <label className="block border-y py-2">
              <span className="block pb-2 text-sm text-muted-foreground">{t('photo')}</span>
              <input ref={inputRef} type="file"
                className="block min-h-11 w-full text-sm file:mr-3 file:h-11 file:border-0 file:bg-secondary file:px-4 file:text-secondary-foreground"
                accept={ACCEPTED_INSPIRATION_INPUT} required
                disabled={create.isPending || remove.isPending} onChange={(event) => {
                  if (create.isPending || remove.isPending) return;
                  const selected = event.target.files?.[0] ?? null;
                  create.reset();
                  remove.reset();
                  setValidationError(null);
                  setFile(null);
                  if (!selected) return;
                  const extension = `.${selected.name.split('.').pop()?.toLowerCase()}`;
                  if (!ACCEPTED_INSPIRATION_INPUT.split(',').includes(extension)
                      || !['image/jpeg', 'image/png', 'image/webp'].includes(selected.type)) {
                    setValidationError('invalidPhoto');
                    return;
                  }
                  if (selected.size > 10 * 1024 * 1024) {
                    setValidationError('photoTooLarge');
                    return;
                  }
                  setFile(selected);
                }} />
            </label>
            <Button className="h-11 w-full" disabled={!file || create.isPending || remove.isPending || create.isSuccess}>
              {create.isPending ? t('working') : t('create')}
            </Button>
          </form>
          {errorKey && <p role="alert" className="pt-3 text-sm text-destructive">{t(errorKey)}</p>}
          {create.isSuccess && !errorKey && <p role="status" className="pt-3 text-sm">{t('saved')}</p>}
        </>
      }
    >
      {looks.isPending && <p role="status">{common('loading')}</p>}
      {looks.data?.length === 0 && <p className="text-muted-foreground">{t('empty')}</p>}
      {looks.data?.map((look) => (
        <LookSection
          key={look.id}
          look={look}
          busy={remove.isPending || create.isPending}
          onDelete={() => {
            if (create.isPending || remove.isPending) return;
            if (!confirm(t('deleteConfirm'))) return;
            create.reset();
            setValidationError(null);
            remove.mutate(look.id);
          }}
        />
      ))}
    </PlaceScreen>
  );
}
