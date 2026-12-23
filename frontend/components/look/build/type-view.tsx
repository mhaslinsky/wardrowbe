'use client';

import { useEffect, useRef, useState } from 'react';
import Image from 'next/image';
import { Pin, X } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { useQueryClient } from '@tanstack/react-query';

import { TILE_GAP } from '@/components/look/list-grid';
import { clothesClass } from '@/components/look/tile';
import { garmentImageUrl } from '@/lib/garment-image';
import { queryKeys } from '@/lib/hooks/query-keys';
import { useItemPages } from '@/lib/hooks/use-items';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { Item, ItemFilter } from '@/lib/types';
import { cn } from '@/lib/utils';
import { ADD_BELOW, coversBottom, ROW_GROUP, ROWS, rowOfType, type BuildPiece, type Row } from './pieces';

export type Kind = Row | (typeof ADD_BELOW)[number] | 'extras';

const PAGE_SIZE = 30;
const ASK_AFTER_MS = 200;
// Four tiles and their three gaps fill the phone's width.
const TRAY_TILE = 'w-[calc((100%-1.125rem)/4)] shrink-0 lg:w-32';

const isRow = (kind: Kind | null): kind is Row => (ROWS as readonly (Kind | null)[]).includes(kind);

function filtersFor(kind: Kind | null, search: string): ItemFilter {
  const filters: ItemFilter = { is_archived: false, sort_by: 'wear_count', sort_order: 'desc' };
  if (search) filters.search = search;
  if (kind === 'extras') filters.group = 'extras';
  else if (isRow(kind)) {
    // Words search the whole closet, so that any piece can be typed whatever comes next.
    if (!search) filters.group = ROW_GROUP[kind];
  } else if (kind === 'watch') {
    filters.watches = true;
  } else if (kind) filters.type = kind;
  return filters;
}

interface TypeViewProps {
  items: BuildPiece[];
  pinnedIds: ReadonlySet<string>;
  pinnedRows: readonly Row[];
  start: Kind | null;
  /** The line about the last tap, such as what it replaced. */
  notice: React.ReactNode;
  /** Something else is being done, such as saving. */
  paused: boolean;
  /** Too little height for the tray beside the box and the matches. */
  short: boolean;
  /** False when the piece was refused. */
  onAdd: (piece: Item) => boolean;
  onRemove: (id: string) => void;
  onBack: () => void;
}

export function TypeView({ items, pinnedIds, pinnedRows, start, notice, paused, short, onAdd, onRemove, onBack }: TypeViewProps) {
  const t = useTranslations('outfits.build');
  const typeLabel = useTypeLabel();
  const queryClient = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [typed, setTyped] = useState('');
  const [asked, setAsked] = useState('');
  const [chosenKind, setChosenKind] = useState<Kind | null>(start);
  const [pageCount, setPageCount] = useState(1);
  // The question an Enter came before the answer to; it holds only while nothing else changes.
  const [waiting, setWaiting] = useState<{ typed: string; kind: Kind | null; items: BuildPiece[] } | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const words = typed.trim();

  const covered = items.some(coversBottom);
  const missing = ROWS.filter((row) => !pinnedRows.includes(row) && !(row === 'bottom' && covered)
    && !items.some((item) => rowOfType(item.type) === row));
  const kind = chosenKind ?? missing[0] ?? null;

  useEffect(() => {
    if (words === asked) return;
    const timer = setTimeout(() => {
      setAsked(words);
      setPageCount(1);
    }, ASK_AFTER_MS);
    return () => clearTimeout(timer);
  }, [words, asked]);

  // Each question has its own cache entry, so a late answer never lands on a newer one.
  const pages = useItemPages(filtersFor(kind, asked), pageCount, PAGE_SIZE);
  const answered = pages.loadedPages > 0;
  const last = useRef({ items: [] as Item[], total: 0, hasMore: false, words: '', kind });
  if (answered) last.current = { items: pages.items, total: pages.total, hasMore: pages.hasMore, words: asked, kind };
  // The last answer stays up while the words change, but never under another kind's name.
  const shown = last.current.kind === kind ? last.current : { items: [], total: 0, hasMore: false, words: '' };
  // Stable, so the server's order holds within each half.
  const matches = shown.words && isRow(kind)
    ? [...shown.items].sort((first, second) => Number(rowOfType(second.type) === kind) - Number(rowOfType(first.type) === kind))
    : shown.items;
  const chosen = new Set(items.map((item) => item.id));
  const current = answered && asked === words;
  const first = current && words ? matches.find((item) => !chosen.has(item.id)) : undefined;

  const toTop = () => {
    if (scroller.current) scroller.current.scrollTop = 0;
  };
  const choose = (next: Kind) => {
    setChosenKind(next);
    setPageCount(1);
    toTop();
    input.current?.focus();
  };
  const add = (item: Item) => {
    // Any tap on a match ends a waiting Enter, a refused one too.
    setWaiting(null);
    if (chosen.has(item.id)) return;
    toTop();
    if (!onAdd(item)) return;
    setTyped('');
    setAsked('');
    setChosenKind(null);
    setPageCount(1);
  };

  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!waiting) return;
    const over = paused || pages.isError || waiting.typed !== typed || waiting.kind !== kind || waiting.items !== items;
    if (!over && !current) return;
    setWaiting(null);
    if (!over && first) add(first);
  });

  const enter = (event: React.FormEvent) => {
    event.preventDefault();
    if (!words) return;
    if (current) {
      if (first) add(first);
      return;
    }
    setAsked(words);
    setPageCount(1);
    setWaiting({ typed, kind, items });
  };

  const kindName = (value: Kind) => (isRow(value) ? t(`rows.${value}`) : value === 'extras' ? t('extras') : value === 'watch' ? t('watchBand') : typeLabel(value));
  const name = (piece: { name?: string | null; type: string }) => piece.name || typeLabel(piece.type);
  const order = (piece: BuildPiece) => {
    const row = rowOfType(piece.type);
    return row ? ROWS.indexOf(row) : ROWS.length;
  };
  const gaps: Kind[] = [...missing, ...(chosenKind && !missing.includes(chosenKind as Row) && chosenKind !== 'extras' ? [chosenKind] : []), 'extras'];
  // Keeps the keyboard up: a button must not take the focus from the box.
  const keepFocus = (event: React.MouseEvent) => event.preventDefault();

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {!short && <ul aria-label={t('tray')} className={cn('flex shrink-0 overflow-x-auto border-b [scrollbar-width:none] lg:order-1', TILE_GAP)}>
        {[...items].sort((one, two) => order(one) - order(two)).map((piece) => {
          const source = garmentImageUrl(piece, 'small');
          return (
            <li key={piece.id} className={TRAY_TILE}>
              <button type="button" onMouseDown={keepFocus} onClick={() => onRemove(piece.id)} aria-label={t('remove', { name: name(piece) })} className="relative flex h-[126px] w-full flex-col text-left">
                <span className="relative block h-[84px] shrink-0 bg-plate">
                  {source && <Image src={source} alt="" fill sizes="128px" className={cn(clothesClass(source), 'object-contain px-2.5 py-1.5')} />}
                  <X aria-hidden className="absolute right-0.5 top-0.5 h-[18px] w-[18px] rounded bg-plate p-0.5 text-plate-foreground" />
                  {pinnedIds.has(piece.id) && <Pin aria-hidden className="absolute left-0.5 top-0.5 h-[18px] w-[18px] rounded bg-plate fill-current p-0.5 text-plate-foreground" />}
                </span>
                <span className="mx-1.5 mt-1 line-clamp-2 text-xs leading-4">{name(piece)}</span>
              </button>
            </li>
          );
        })}
        {gaps.map((gap) => (
          <li key={gap} className={TRAY_TILE}>
            <button
              type="button"
              onMouseDown={keepFocus}
              onClick={() => choose(gap)}
              aria-current={gap === kind}
              className={cn(
                'h-[84px] w-full bg-muted px-1 text-label uppercase text-muted-foreground',
                gap === kind && 'border-b-2 border-highlight font-bold text-highlight'
              )}
            >
              {kindName(gap)}
            </button>
          </li>
        ))}
      </ul>}

      <form onSubmit={enter} className="order-last flex shrink-0 items-center gap-1 border-t bg-background pl-4 pr-2 lg:order-2 lg:border-b lg:border-t-0">
        <input
          ref={input}
          autoFocus
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
          aria-label={t('typeAPiece')}
          placeholder={t('typeAPiece')}
          enterKeyHint="go"
          autoComplete="off"
          className="h-14 min-w-0 flex-1 bg-transparent text-xl outline-none placeholder:text-muted-foreground"
        />
        {typed && (
          <button type="button" onMouseDown={keepFocus} onClick={() => setTyped('')} aria-label={t('clear')} className="flex h-11 w-11 shrink-0 items-center justify-center">
            <X className="h-5 w-5" />
          </button>
        )}
        <button type="button" onClick={onBack} className="min-h-11 shrink-0 px-2 font-title text-action uppercase">
          {t('swipeInstead')}
        </button>
      </form>

      <div className="shrink-0 lg:order-2">{notice}</div>

      <div ref={scroller} data-matches className="min-h-0 flex-1 overflow-y-auto overscroll-contain lg:order-3">
        {pages.isError && (
          <button type="button" onClick={() => void queryClient.refetchQueries({ queryKey: queryKeys.items.all })} className="min-h-11 w-full text-label uppercase">
            {t('rowError')}
          </button>
        )}
        {answered || shown.items.length > 0 ? (
          matches.length === 0 ? (
            <p role="status" className="px-4 py-6 text-lg font-medium">
              {shown.words ? t('noMatch', { query: shown.words }) : t('nothingHere')}
            </p>
          ) : (
            <>
              <h2 aria-live="polite" className={cn('px-4 pb-2 pt-3 text-label uppercase text-muted-foreground', short && 'sr-only')}>
                {shown.words ? t('matches', { count: shown.total })
                  : kind ? t('toChoose', { kind: kindName(kind), count: shown.total })
                  : t('allToChoose', { count: shown.total })}
              </h2>
              <ul aria-busy={!current} className={cn('grid grid-cols-3 sm:grid-cols-4 lg:grid-cols-6', TILE_GAP)}>
                {matches.map((item) => {
                  const source = garmentImageUrl(item, 'card');
                  return (
                    <li key={item.id} className="min-w-0">
                      <button type="button" onMouseDown={keepFocus} onClick={() => add(item)} aria-label={t('addPiece', { name: name(item) })} aria-disabled={chosen.has(item.id)} className="flex h-full w-full flex-col pb-3 text-left">
                        <span className={cn('relative block w-full shrink-0 bg-plate', short ? 'h-16' : 'h-[126px] lg:h-40', item.id === first?.id && 'border-b-[3px] border-highlight')}>
                          {source && <Image src={source} alt="" fill sizes="(max-width: 640px) 33vw, 200px" className={cn(clothesClass(source), 'object-contain p-2')} />}
                        </span>
                        <span className="mx-2 mt-2 min-h-3.5 text-[0.5625rem] uppercase tracking-wider text-muted-foreground">
                          {chosen.has(item.id) ? t('inOutfit') : item.needs_wash ? t('needsWash') : item.brand}
                        </span>
                        <span className="mx-2 line-clamp-2 text-[0.8125rem] leading-4">{name(item)}</span>
                      </button>
                    </li>
                  );
                })}
              </ul>
              {shown.hasMore && (
                <button type="button" onMouseDown={keepFocus} onClick={() => setPageCount(pages.loadedPages + 1)} disabled={pages.isFetching} className="min-h-11 w-full text-label uppercase">
                  {t('showMore')}
                </button>
              )}
            </>
          )
        ) : null}
      </div>
    </div>
  );
}
