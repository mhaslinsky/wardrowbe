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

/** What to call each pair: unnamed ones by color, type and subtype, and any still alike by number. */
function usePairNames(pairs: BuildPiece[]): string[] {
  const t = useTranslations('outfits.details');
  const typeLabel = useTypeLabel();
  const colorLabel = useColorLabel();
  const subtypeLabel = useSubtypeLabel();
  const names = pairs.map((pair) => {
    if (pair.name) return pair.name;
    const kind = typeLabel(pair.type);
    const plain = pair.primary_color ? t('plainNameOne', { color: colorLabel(pair.primary_color), piece: kind }) : kind;
    return pair.subtype ? `${plain} (${subtypeLabel(pair.subtype)})` : plain;
  });
  return names.map((name, position) => {
    const before = names.slice(0, position).filter((other) => other === name).length;
    return before > 0 ? `${name} ${before + 1}` : name;
  });
}

function Bubble({ hint, onSwap, onHide }: {
  hint: Hint;
  onSwap: (piece: BuildPiece, event: React.MouseEvent) => void;
  onHide: (event: React.MouseEvent) => void;
}) {
  const t = useTranslations('outfits.build');
  const names = usePairNames(hint.fitting);
  const [open, setOpen] = useState<'tapped' | 'focused' | null>(null);
  const pairs = useRef<HTMLUListElement>(null);
  useEffect(() => {
    if (open === 'focused') pairs.current?.querySelector('button')?.focus();
  }, [open]);
  const words = t(`hints.${hint.text}`);
  // The pairs can run out while the pictures are open.
  const canPick = !!hint.brokenBy && hint.fitting.length > 0;
  const sentence = 'min-w-0 py-1 text-[0.8125rem] leading-4';

  return (
    <div role="group" aria-label={words} onMouseDown={keepFocus} className="flex max-w-full items-center rounded-2xl border bg-background text-foreground motion-safe:animate-in motion-safe:fade-in">
      {open && canPick ? (
        <ul ref={pairs} className="flex min-w-0 pl-1">
          {hint.fitting.map((pair, position) => {
            const source = garmentImageUrl(pair, 'small');
            const name = names[position];
            return (
              <li key={pair.id}>
                <button type="button" title={name} aria-label={t('hints.swapIn', { name })} onClick={(event) => onSwap(pair, event)} className="relative flex h-[50px] w-11 items-center justify-center lg:w-14">
                  {source
                    ? <Image src={source} alt="" fill sizes="56px" className={cn(clothesClass(source), 'object-contain p-0.5')} />
                    : <span className="line-clamp-3 break-words text-[0.625rem] leading-3">{name}</span>}
                </button>
              </li>
            );
          })}
        </ul>
      ) : canPick ? (
        <button type="button" aria-expanded={false} onClick={(event) => setOpen(byKeyboard(event) ? 'focused' : 'tapped')} className="flex min-h-11 min-w-0 items-center gap-1 pl-4 text-left">
          <span className={sentence}>{words}</span>
          <ChevronRight aria-hidden className="h-4 w-4 shrink-0" />
        </button>
      ) : (
        <p className={cn(sentence, 'pl-4')}>{words}</p>
      )}
      <button type="button" aria-label={t('hints.hide')} onClick={onHide} className="flex h-11 w-11 shrink-0 items-center justify-center">
        <X className="h-4 w-4" />
      </button>
    </div>
  );
}

/** A line kept free above the small pieces while there are socks, so that a hint moves nothing. */
export function HintPlace({ hints, onSwap, className }: {
  hints: ReturnType<typeof useHint>;
  /** `out` is the pair that breaks the rule. */
  onSwap: (out: string, piece: BuildPiece) => void;
  className?: string;
}) {
  const t = useTranslations('outfits.build');
  const place = useRef<HTMLDivElement>(null);
  const { hint, hasPlace, pieces, hide } = hints;
  if (!hasPlace) return null;
  const leave = (event: React.MouseEvent) => {
    if (byKeyboard(event)) place.current?.focus();
  };
  return (
    <div ref={place} tabIndex={-1} data-hint-place className={cn('flex h-14 shrink-0 items-center justify-center px-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring', className)}>
      <p role="status" className="sr-only">{hint && t(`hints.${hint.text}`)}</p>
      {hint && (
        <Bubble
          key={pieces}
          hint={hint}
          onSwap={(piece, event) => {
            leave(event);
            if (hint.brokenBy) onSwap(hint.brokenBy, piece);
          }}
          onHide={(event) => {
            leave(event);
            hide();
          }}
        />
      )}
    </div>
  );
}
