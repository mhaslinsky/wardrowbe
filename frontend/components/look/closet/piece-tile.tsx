'use client';

import Image from 'next/image';
import { Droplets, Heart, Loader2 } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { PieceCaption } from '@/components/look/piece-caption';
import { Checkbox } from '@/components/ui/checkbox';
import { garmentImageUrl } from '@/lib/garment-image';
import { formatAnalyzingElapsed, tagProcessingLabel } from '@/lib/hooks/use-items';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { Item } from '@/lib/types';
import { cn } from '@/lib/utils';

export interface PieceActions {
  onOpen: (id: string) => void;
  onSelect: (id: string, checked: boolean) => void;
  onRetry: (id: string) => void;
  onRetryBackgroundRemoval: (id: string) => void;
  onCancelAnalysis: (id: string) => void;
  onDismissError: (id: string) => void;
  onRestore?: (id: string) => void;
  isRestoring?: boolean;
}

const WORD_BUTTON = 'min-h-11 min-w-11 text-left font-title text-label uppercase underline underline-offset-4 disabled:text-muted-foreground';

export function PieceTile({ item, across, selecting, selected, errorDismissed, actions }: {
  item: Item;
  across: 2 | 3;
  selecting: boolean;
  selected: boolean;
  errorDismissed: boolean;
  actions: PieceActions;
}) {
  const t = useTranslations('wardrobe');
  const typeLabel = useTypeLabel();
  const name = item.name || typeLabel(item.type);
  const image = garmentImageUrl(item, 'card');
  const open = () => actions.onOpen(item.id);
  const pressPhoto = () => (selecting ? actions.onSelect(item.id, !selected) : open());

  return (
    <li className={cn('group relative flex min-w-0 flex-col pb-4', selected && 'bg-highlight-soft')}>
      {/* For touch and mouse; keyboards use the name and the checkbox. */}
      <div className="relative aspect-square cursor-pointer bg-plate" onClick={pressPhoto}>
        {image ? (
          <Image
            src={image}
            alt={name}
            fill
            className="object-contain p-3 mix-blend-multiply"
            sizes={`(min-width: 1024px) 20vw, ${across === 3 ? '33vw' : '50vw'}`}
          />
        ) : (
          <div className="flex h-full items-center justify-center text-text text-photo-ink">{typeLabel(item.type)}</div>
        )}
      </div>
      {selecting && (
        <label className="absolute left-0 top-0 flex h-11 w-11 items-center justify-center">
          <Checkbox
            checked={selected}
            aria-label={name}
            onCheckedChange={(checked) => actions.onSelect(item.id, checked === true)}
            className="bg-background"
          />
        </label>
      )}
      <div className={cn('flex flex-col pt-2', across === 3 ? 'px-2' : 'px-4')}>
        <PieceCaption
          brand={item.brand}
          extra={t('worn', { count: item.wear_count })}
          name={
            <button type="button" onClick={open} className="line-clamp-2 w-full text-left font-sans">
              {name}
            </button>
          }
          // Three across is too narrow for the brand and the count on one line.
          className={cn(across === 3 && 'max-lg:[&>div]:flex-wrap max-lg:[&>div]:gap-x-1')}
        />
        <PieceStates item={item} errorDismissed={errorDismissed} actions={actions} />
        {actions.onRestore && (
          <button
            type="button"
            className={WORD_BUTTON}
            disabled={actions.isRestoring}
            aria-label={t('archive.restoreNamed', { name })}
            onClick={() => actions.onRestore?.(item.id)}
          >
            {t('archive.restore')}
          </button>
        )}
      </div>
    </li>
  );
}

function PieceStates({ item: piece, errorDismissed: dismissed, actions: act }: {
  item: Item;
  errorDismissed: boolean;
  actions: PieceActions;
}) {
  const t = useTranslations('wardrobe');
  const tc = useTranslations('common');
  const kind = piece.processing_kind;
  const several = piece.quantity > 1 && (piece.type ?? '').trim().toLowerCase() !== 'glasses';
  return (
    <div className="text-label font-normal tracking-normal text-muted-foreground">
      {piece.favorite && (
        <p className="flex items-center gap-1">
          <Heart aria-hidden className="h-3 w-3 fill-current text-highlight" />
          {t('favorite')}
        </p>
      )}
      {piece.needs_wash && (
        <p className="flex items-center gap-1">
          <Droplets aria-hidden className="h-3 w-3" />
          {t('needsWash')}
        </p>
      )}
      {piece.is_archived && <p>{t('archive.filter')}</p>}
      {several && <p>{t('cleanCount', { clean: piece.clean_count, total: piece.quantity })}</p>}
      {piece.status === 'processing' && (
        <div className="flex flex-wrap items-center gap-x-2">
          <p className="flex items-center gap-1">
            <Loader2 aria-hidden className="h-3 w-3 animate-spin" />
            {processingText(piece, t)}
          </p>
          <button type="button" className={WORD_BUTTON} onClick={() => act.onCancelAnalysis(piece.id)}>
            {tc('cancel')}
          </button>
        </div>
      )}
      {piece.status === 'error' && !dismissed && (
        <div>
          <p className="text-danger">
            {kind === 'background_removal'
              ? t('ai.backgroundRemovalFailed')
              : kind === 'rotate'
                ? t('ai.rotateFailed')
                : t('ai.analysisFailed')}
          </p>
          {!kind && piece.ai_error && (
            <p className="line-clamp-2" title={piece.ai_error}>{piece.ai_error}</p>
          )}
          <div className="flex gap-3">
            {/* A failed rotation does not record its direction, so a retry would have to guess. */}
            {kind !== 'rotate' && (
              <button
                type="button"
                className={WORD_BUTTON}
                onClick={() => (kind === 'background_removal' ? act.onRetryBackgroundRemoval : act.onRetry)(piece.id)}
              >
                {tc('retry')}
              </button>
            )}
            <button type="button" className={WORD_BUTTON} onClick={() => act.onDismissError(piece.id)}>
              {t('ai.dismiss')}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function processingText(piece: Item, t: ReturnType<typeof useTranslations<'wardrobe'>>) {
  const label = tagProcessingLabel(piece);
  const started = piece.ai_started_at;
  if (label === 'removing_background') {
    return started
      ? t('ai.removingBackgroundElapsed', { elapsed: formatAnalyzingElapsed(started) })
      : t('ai.removeBackgroundQueued');
  }
  if (label === 'rotating') return started ? t('ai.rotating') : t('ai.rotateQueued');
  return label === 'analyzing' && started
    ? t('ai.analyzingElapsed', { elapsed: formatAnalyzingElapsed(started) })
    : t('ai.queued');
}
