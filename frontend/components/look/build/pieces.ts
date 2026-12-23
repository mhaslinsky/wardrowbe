import { ITEM_ROLE, slotsForType } from '@/lib/studio/canonical-order';
import type { StudioItem } from '@/lib/studio/editor-state';

export type BuildPiece = StudioItem & { needs_wash?: boolean; medium_url?: string | null; subtype?: string | null };

type Kinded = { type: string; subtype?: string | null };

/** A watch, or a band filed under accessories. The server's `watches` filter has the same rule. */
export function isWatch(piece: Kinded): boolean {
  return piece.type === 'watch' || (piece.type === 'accessories' && !!piece.subtype?.toLowerCase().startsWith('watch'));
}

export const ROWS = ['layer', 'top', 'bottom', 'shoes'] as const;
export type Row = (typeof ROWS)[number];

export const ROW_GROUP: Record<Row, string> = { layer: 'layers', top: 'tops', bottom: 'bottoms', shoes: 'shoes' };

export const ADD_BELOW = ['belt', 'socks', 'watch'] as const;

/** Whether a piece is what this button below the rows adds; `watch` means a watch or a band. */
export function isBelowKind(piece: Kinded, kind: (typeof ADD_BELOW)[number]): boolean {
  return kind === 'watch' ? isWatch(piece) : piece.type === kind;
}

const ROLE_ROW: Record<string, Row> = {
  full_body: 'top',
  base_top: 'top',
  mid_layer: 'layer',
  suit: 'layer',
  outer_layer: 'layer',
  bottom: 'bottom',
  legwear: 'bottom',
  footwear: 'shoes',
};

export function rowOfType(type: string): Row | null {
  // Mirrors needs_base_top in the backend vocabulary, which the generated file leaves out.
  if (type === 'sweater') return 'layer';
  return ROLE_ROW[ITEM_ROLE[type]] ?? null;
}

/** A one-piece or a suit is the bottom as well. */
export function coversBottom(piece: { type: string } | null | undefined): boolean {
  return !!piece && rowOfType(piece.type) !== 'bottom' && slotsForType(piece.type).includes('bottom');
}

export function toPiece(item: {
  id: string;
  type: string;
  subtype?: string | null;
  name?: string | null;
  thumbnail_url?: string | null;
  medium_url?: string | null;
  image_url?: string | null;
  primary_color?: string | null;
  subtype?: string | null;
  needs_wash?: boolean;
}): BuildPiece {
  return {
    id: item.id,
    type: item.type,
    subtype: item.subtype ?? null,
    name: item.name ?? null,
    thumbnail_url: item.thumbnail_url ?? null,
    medium_url: item.medium_url ?? null,
    image_url: item.image_url ?? null,
    primary_color: item.primary_color ?? null,
    subtype: item.subtype ?? null,
    needs_wash: item.needs_wash,
  };
}
