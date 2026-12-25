'use client';

import { useEffect, useRef, useState } from 'react';
import Image from 'next/image';
import { ChevronRight, X } from 'lucide-react';
import { useTranslations } from 'next-intl';

import { clothesClass } from '@/components/look/tile';
import { garmentImageUrl } from '@/lib/garment-image';
import { useColorLabel, useSubtypeLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { cn } from '@/lib/utils';
import type { BuildPiece } from './pieces';
import type { Hint, useHint } from './use-hint';

// Keeps the keyboard up while typing: a tap must not take the focus from the box.
const keepFocus = (event: React.MouseEvent) => event.preventDefault();
// A keyboard or screen reader click carries no count, and needs somewhere to go on from.
const byKeyboard = (event: React.MouseEvent) => event.detail === 0;

// In Latin letters: a sentence with two such names takes two lines on the narrowest phone.
const LONGEST_NAME = 18;
// Chinese, Japanese and Korean letters are twice as wide.
const widthOf = (letter: string) => (/[\u1100-\u11ff\u2e80-\ud7ff\uf900-\ufaff\uff00-\uff60]/.test(letter) ? 2 : 1);
export function cutShort(name: string): string {
  let room = LONGEST_NAME;
  const letters = Array.from(name);
  const end = letters.findIndex((letter) => (room -= widthOf(letter)) < 0);
  if (end < 0) return name;
  const start = letters.slice(0, end).join('');
  // At the end of a word where there is one; Japanese and Chinese names have no spaces.
  return `${start.replace(/\s+\S*$/, '')}…`;
}

/** What to call each piece: unnamed ones by color, type and subtype, and any still alike by number. */
function usePieceNames(pieces: BuildPiece[]): string[] {
  const t = useTranslations('outfits.details');
  const typeLabel = useTypeLabel();
  const colorLabel = useColorLabel();
  const subtypeLabel = useSubtypeLabel();
  const names = pieces.map((piece) => {
    if (piece.name) return piece.name;
    const kind = typeLabel(piece.type);
    const plain = piece.primary_color ? t('plainNameOne', { color: colorLabel(piece.primary_color), piece: kind }) : kind;
    return piece.subtype ? `${plain} (${subtypeLabel(piece.subtype)})` : plain;
  });
  return names.map((name, position) => {
    const before = names.slice(0, position).filter((other) => other === name).length;
    return before > 0 ? `${name} ${before + 1}` : name;
  });
}

/** The sentence for a hint: whole for a screen reader, with a long name cut short for the bubble. */
function useHintWords(hint: Hint | null, items: readonly BuildPiece[]): { whole: string; short: string } {
  const t = useTranslations('outfits.build');
  const missing = hint?.text === 'wearWith';
  const asking = items.find((item) => item.id === hint?.askedBy);
  const across = missing ? hint.fitting[0] : items.find((item) => item.id === hint?.brokenBy);
  const names = usePieceNames([asking, across].filter((piece): piece is BuildPiece => !!piece));
  const say = ([name = '', other = '']: string[]) => {
    if (!hint) return '';
    if (missing && hint.fitting.length === 0) return t('hints.wearWithNone', { name });
    if (missing && hint.fitting.length > 1) return t('hints.wearWithAny', { name });
    if (missing || hint.text === 'neverWith') return t(`hints.${hint.text}`, { name, other });
    return t(`hints.${hint.text}`);
  };
  // The dots of a cut name also end the sentence.
  return { whole: say(names), short: say(names.map(cutShort)).replace(/…[.。]$/, '…') };
}

function Bubble({ hint, words, onPick, onHide }: {
  hint: Hint;
  words: { whole: string; short: string };
  onPick: (piece: BuildPiece, event: React.MouseEvent) => void;
  onHide: (event: React.MouseEvent) => void;
}) {
  const t = useTranslations('outfits.build');
  const names = usePieceNames(hint.fitting);
  const [open, setOpen] = useState<'tapped' | 'focused' | null>(null);
  const pictures = useRef<HTMLUListElement>(null);
  useEffect(() => {
    if (open === 'focused') pictures.current?.querySelector('button')?.focus();
  }, [open]);
  // The pieces can run out while the pictures are open.
  const canPick = hint.fitting.length > 0;
  const sentence = 'min-w-0 py-1 text-[0.8125rem] leading-4';

  return (
    <div role="group" aria-label={words.whole} onMouseDown={keepFocus} className="flex max-w-full items-center rounded-2xl border bg-background text-foreground motion-safe:animate-in motion-safe:fade-in">
      {open && canPick ? (
        <ul ref={pictures} className="flex min-w-0 pl-1">
          {hint.fitting.map((piece, position) => {
            const source = garmentImageUrl(piece, 'small');
            const name = names[position];
            return (
              <li key={piece.id}>
                <button type="button" title={name} aria-label={hint.brokenBy ? t('hints.swapIn', { name }) : t('addPiece', { name })} onClick={(event) => onPick(piece, event)} className="relative flex h-[50px] w-11 items-center justify-center lg:w-14">
                  {source
                    ? <Image src={source} alt="" fill sizes="56px" className={cn(clothesClass(source), 'object-contain p-0.5')} />
                    : <span className="line-clamp-3 break-words text-[0.625rem] leading-3">{name}</span>}
                </button>
              </li>
            );
          })}
        </ul>
      ) : canPick ? (
        <button type="button" aria-expanded={false} aria-label={words.whole} onClick={(event) => setOpen(byKeyboard(event) ? 'focused' : 'tapped')} className="flex min-h-11 min-w-0 items-center gap-1 pl-4 text-left">
          <span className={sentence}>{words.short}</span>
          <ChevronRight aria-hidden className="h-4 w-4 shrink-0" />
        </button>
      ) : (
        <p className={cn(sentence, 'pl-4')}>{words.short}</p>
      )}
      <button type="button" aria-label={t('hints.hide')} onClick={onHide} className="flex h-11 w-11 shrink-0 items-center justify-center">
        <X className="h-4 w-4" />
      </button>
    </div>
  );
}

/** A line kept free above the small pieces while a hint can come, so that it moves nothing. */
export function HintPlace({ hints, items, onPick, refusal, notice, className }: {
  hints: ReturnType<typeof useHint>;
  items: readonly BuildPiece[];
  onPick: (hint: Hint, piece: BuildPiece) => void;
  /** Why the last pick did nothing, in place of the hint. */
  refusal?: React.ReactNode;
  /** What the last pick replaced, while there is no hint. */
  notice?: React.ReactNode;
  className?: string;
}) {
  const place = useRef<HTMLDivElement>(null);
  const { hint, hasPlace, pieces, hide } = hints;
  const words = useHintWords(hint, items);
  const leave = (event: React.MouseEvent) => {
    if (byKeyboard(event)) place.current?.focus();
  };
  // Words are only spoken in a region that was there before them, so it is outside the line.
  const spoken = <p role="status" className="sr-only">{!refusal && words.whole}</p>;
  if (!hasPlace) return spoken;
  return (
    <>
      {spoken}
      <div ref={place} tabIndex={-1} data-hint-place className={cn('flex h-14 shrink-0 items-center justify-center px-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring', className)}>
        {refusal || (hint ? (
          <Bubble
            key={pieces}
            hint={hint}
            words={words}
            onPick={(piece, event) => {
              leave(event);
              onPick(hint, piece);
            }}
            onHide={(event) => {
              leave(event);
              hide();
            }}
          />
        ) : notice)}
      </div>
    </>
  );
}
