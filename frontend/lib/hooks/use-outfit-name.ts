import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useLocale, useTranslations } from 'next-intl';

import type { BuildPiece } from '@/components/look/build/pieces';
import { api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import { useColorLabel, useSubtypeLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { ITEM_ROLE } from '@/lib/studio/canonical-order';

// Which piece a plain name is about, and whose colors are seen first.
const MAIN_ROLES = ['full_body', 'suit', 'bottom', 'base_top', 'mid_layer', 'outer_layer', 'footwear'];
const SEEN_ROLES = ['outer_layer', 'suit', 'full_body', 'mid_layer', 'base_top', 'bottom', 'legwear', 'footwear'];

function byRole(items: readonly BuildPiece[], roles: string[]) {
  const rank = (piece: BuildPiece) => {
    const position = roles.indexOf(ITEM_ROLE[piece.type]);
    return position < 0 ? roles.length : position;
  };
  return [...items].sort((first, second) => rank(first) - rank(second));
}

function usePlainName(items: readonly BuildPiece[]): string {
  const t = useTranslations('outfits.details');
  const locale = useLocale();
  const colorLabel = useColorLabel();
  const typeLabel = useTypeLabel();
  const subtypeLabel = useSubtypeLabel();
  const main = byRole(items, MAIN_ROLES)[0];
  if (!main) return '';
  // German writes its nouns with a capital, inside a sentence as well.
  const within = (label: string) => (locale === 'de' ? label : label.toLocaleLowerCase(locale));
  const piece = within(main.subtype ? subtypeLabel(main.subtype) : typeLabel(main.type));
  const colors = Array.from(new Set(
    byRole(items, SEEN_ROLES).flatMap((item) => (item.primary_color ? [item.primary_color] : []))
  )).map((color) => within(colorLabel(color)));
  const name = colors.length > 1 ? t('plainNameTwo', { first: colors[0], second: colors[1], piece })
    : colors.length === 1 ? t('plainNameOne', { color: colors[0], piece })
      : piece;
  return (name.charAt(0).toLocaleUpperCase(locale) + name.slice(1)).slice(0, 100);
}

interface OutfitNameOptions {
  /** The save sheet of a new outfit is open. */
  open: boolean;
  owner?: string;
  items: readonly BuildPiece[];
  /** What the person typed, or the name the outfit came with. */
  name: string;
}

/** The name box of a new outfit: filled with a suggestion until the person has a say. */
export function useOutfitName({ open, owner, items, name }: OutfitNameOptions) {
  const locale = useLocale();
  const plain = usePlainName(items);
  const [touched, setTouched] = useState(false);
  const pieces = items.map((item) => item.id).sort().join();
  // The server takes no more than this.
  const askable = items.length > 0 && items.length <= 20;
  const suggesting = !touched && !name;

  const { data } = useQuery({
    queryKey: queryKeys.outfitName(owner ?? '', locale, pieces),
    // A failure is kept as an answer too, so the same pieces are not asked about again.
    queryFn: () => api
      .post<{ name: string | null }>('/outfits/suggest-name', { items: pieces.split(',') })
      .catch(() => ({ name: null })),
    enabled: open && suggesting && askable,
    staleTime: Infinity,
    gcTime: Infinity,
  });
  const waiting = askable && !data;
  const suggested = waiting ? '' : data?.name || plain;

  return {
    value: suggesting ? suggested : name,
    waiting: suggesting && waiting,
    forSave: (suggesting ? suggested : name.trim()) || plain,
    /** Nobody typed what forSave holds. */
    isSuggestion: suggesting || !name.trim(),
    touch: () => setTouched(true),
    reset: () => setTouched(false),
  };
}
