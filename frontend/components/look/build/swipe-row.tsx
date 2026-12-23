'use client';

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import Image from 'next/image';
import { ChevronLeft, ChevronRight, Pin } from 'lucide-react';
import { useTranslations } from 'next-intl';

import { garmentImageUrl } from '@/lib/garment-image';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { cn } from '@/lib/utils';
import { ROW_GROUP, toPiece, type BuildPiece, type Row } from './pieces';
import { useRowPieces } from './use-row-pieces';

const LOAD_AHEAD = 4;

interface SwipeRowProps {
  row: Row;
  current: BuildPiece | null;
  pinned: boolean;
  /** Whether the row should take the first piece that loads. */
  unfilled: boolean;
  exclude?: (piece: BuildPiece) => boolean;
  onFill: (row: Row, piece: BuildPiece) => void;
  onSwipe: (row: Row, piece: BuildPiece | null) => void;
  onPin: (row: Row) => void;
  className?: string;
}

export function SwipeRow({ row, current, pinned, unfilled, exclude, onFill, onSwipe, onPin, className }: SwipeRowProps) {
  const t = useTranslations('outfits.build');
  const typeLabel = useTypeLabel();
  const { items, hasMore, isFetching, isError, fetchNextPage, refetch } = useRowPieces(ROW_GROUP[row]);
  const [said, setSaid] = useState('');
  // How long the row was when it last asked for more, until the person moves again.
  const askedAt = useRef<number | null>(null);
  const track = useRef<HTMLUListElement>(null);
  // A drafted or picked piece may sit pages ahead, so it leads the row instead of being paged to.
  const [lead, setLead] = useState<BuildPiece | null>(null);

  const slides = useMemo<(BuildPiece | null)[]>(() => {
    const loaded = items.filter((item) => item.id !== lead?.id).map(toPiece);
    const pieces = lead ? [lead, ...loaded] : loaded;
    return [null, ...pieces.filter((piece) => piece.id === current?.id || !exclude?.(piece))];
  }, [items, lead, current?.id, exclude]);
  const index = slides.findIndex((piece) => (piece?.id ?? null) === (current?.id ?? null));

  const shownIndex = useCallback(() => {
    const list = track.current;
    const step = list?.firstElementChild?.clientWidth;
    return list && step ? Math.round(list.scrollLeft / step) : 0;
  }, []);

  useLayoutEffect(() => {
    const list = track.current;
    const step = list?.firstElementChild?.clientWidth;
    if (current && index < 0) {
      setLead(current);
      return;
    }
    if (list && step && index >= 0 && shownIndex() !== index) list.scrollLeft = index * step;
  }, [current, index, slides.length, shownIndex]);

  const first = slides[1];
  useEffect(() => {
    if (unfilled && !current && first) onFill(row, first);
  }, [unfilled, current, first, onFill, row]);

  useEffect(() => {
    if (!hasMore || isFetching || isError || index < slides.length - LOAD_AHEAD) return;
    // A row with no piece at all keeps looking, because there is nothing to move to.
    if (slides.length > 1 && askedAt.current === slides.length) return;
    askedAt.current = slides.length;
    fetchNextPage();
  }, [hasMore, isFetching, isError, index, slides.length, fetchNextPage]);

  const move = (piece: BuildPiece | null) => {
    askedAt.current = null;
    setSaid(piece ? name(piece) : t(`empty.${row}`));
    onSwipe(row, piece);
  };

  const handleScroll = () => {
    if (pinned) return;
    const piece = slides[shownIndex()];
    if (piece !== undefined && (piece?.id ?? null) !== (current?.id ?? null)) move(piece);
  };

  const label = t(`rows.${row}`);
  const name = (piece: BuildPiece) => piece.name || typeLabel(piece.type);
  const step = (by: number) => {
    const piece = slides[index + by];
    if (piece !== undefined) move(piece);
  };
  const arrow = 'absolute top-1/2 z-10 flex h-11 w-11 -translate-y-1/2 items-center justify-center rounded-full bg-background text-foreground disabled:opacity-40';
  const hidden = 'sr-only focus:not-sr-only focus:absolute lg:not-sr-only lg:absolute lg:flex';

  return (
    <section aria-label={label} data-row={row} className={cn('relative min-h-0', className)}>
      <ul
        ref={track}
        tabIndex={pinned ? -1 : 0}
        aria-label={t('swipeToChange', { row: label })}
        onScroll={handleScroll}
        className={cn(
          'flex h-full snap-x snap-mandatory overscroll-x-contain px-[calc(50%-118px)] [scrollbar-width:none] [touch-action:pan-x_pan-y] lg:px-[calc(50%-150px)] [&::-webkit-scrollbar]:hidden',
          pinned ? 'overflow-hidden' : 'overflow-x-auto overflow-y-hidden'
        )}
      >
        {slides.map((piece, position) => {
          const source = garmentImageUrl(piece, 'card');
          return (
            <li
              key={piece?.id ?? 'none'}
              aria-current={position === index}
              className={cn(
                'relative flex h-full w-[236px] shrink-0 snap-center items-center justify-center px-3.5 py-1 lg:w-[300px]',
                pinned && position !== index && 'invisible'
              )}
            >
              {!piece ? (
                <span className="text-label uppercase">{t(`empty.${row}`)}</span>
              ) : source ? (
                <Image src={source} alt={name(piece)} fill sizes="300px" draggable={false} className="pointer-events-none select-none object-contain px-3.5 py-1" />
              ) : (
                <span className="text-center text-text">{name(piece)}</span>
              )}
              {piece?.needs_wash && (
                <span className="absolute bottom-1 rounded-full bg-background px-2 text-label uppercase text-foreground">
                  {t('needsWash')}
                </span>
              )}
            </li>
          );
        })}
      </ul>
      <button type="button" disabled={pinned || index <= 0} onClick={() => step(-1)} className={cn(arrow, hidden, 'left-2 lg:left-[calc(50%-194px)]')} aria-label={t('previous', { row: label })}>
        <ChevronLeft className="h-5 w-5" />
      </button>
      <button type="button" disabled={pinned || index >= slides.length - 1} onClick={() => step(1)} className={cn(arrow, hidden, 'right-2 lg:right-[calc(50%-194px)]')} aria-label={t('next', { row: label })}>
        <ChevronRight className="h-5 w-5" />
      </button>
      <button
        type="button"
        aria-pressed={pinned}
        aria-label={t(pinned ? 'unpin' : 'pin', { name: current ? name(current) : label })}
        onClick={() => onPin(row)}
        className={cn(
          'absolute left-[min(calc(50%+94px),calc(100%-48px))] top-1 flex h-11 w-11 items-center justify-center rounded-full lg:left-[calc(50%+126px)]',
          pinned && 'bg-background text-highlight'
        )}
      >
        <Pin className={cn('h-5 w-5', pinned && 'fill-current')} />
      </button>
      <span aria-live="polite" className="sr-only">{said}</span>
      {isError && (
        <button type="button" onClick={() => void refetch()} className="absolute bottom-1 left-1/2 min-h-11 -translate-x-1/2 bg-background px-3 text-label uppercase text-foreground">
          {t('rowError')}
        </button>
      )}
    </section>
  );
}
