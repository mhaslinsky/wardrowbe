'use client';

import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { WordRow } from '@/components/look/word-row';
import { ItemPicker } from '@/components/shared/item-picker';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { CLOTHING_TYPE_VALUES, ITEM_ROLE } from '@/lib/generated/garment-vocabulary';
import { useItemTypes } from '@/lib/hooks/use-items';
import type { ClothingTypeValue, Item } from '@/lib/types';

const COMMON_TYPES = [
  'shirt', 't-shirt', 'pants', 'jeans', 'chinos', 'trousers', 'joggers', 'sweatpants', 'shoes',
  'sneakers', 'jacket', 'dress',
] as const satisfies readonly ClothingTypeValue[];

// Every other type the person owns follows, so that no piece is found only under All. Only rules can name underwear.
function pickerTypes(owned: readonly string[], forRules: boolean): string[] {
  const common = new Set<string>(COMMON_TYPES);
  return [...COMMON_TYPES, ...CLOTHING_TYPE_VALUES.filter(
    (type) => owned.includes(type) && !common.has(type) && (forRules || ITEM_ROLE[type] !== 'underwear'),
  )];
}

/** The closet to pick one piece from, narrowed by type. */
export function PieceChooser({ selectedIds, onToggle, forRules = false, withoutId, typeAction, heightClass }: {
  selectedIds: Set<string>;
  onToggle: (piece: Item) => void;
  /** Also underwear and pieces in the wash. */
  forRules?: boolean;
  withoutId?: string;
  /** Shown above the pieces of a chosen type. */
  typeAction?: (type: string) => React.ReactNode;
  heightClass: string;
}) {
  const t = useTranslations('suggest.baseItem');
  const types = useTranslations('constants.types');
  const { data: owned = [] } = useItemTypes();
  const [type, setType] = useState('');
  return (
    <>
      <WordRow
        label={t('dialogTitle')}
        words={[{ key: '', name: t('all') }, ...pickerTypes(owned.map((entry) => entry.type), forRules).map((value) => ({ key: value, name: types(value) }))]}
        current={type}
        onChoose={setType}
      />
      {type && typeAction && <div>{typeAction(type)}</div>}
      <ItemPicker
        key={type}
        selectedIds={selectedIds}
        onToggle={onToggle}
        filterType={type || undefined}
        outfitTypesOnly={!forRules}
        hideNeedsWash={!forRules}
        withoutId={withoutId}
        heightClass={heightClass}
      />
    </>
  );
}

export function PiecePicker({ piece, onPick, onClose, onCloseAutoFocus }: {
  onClose: () => void;
  onCloseAutoFocus: (event: Event) => void;
  piece: Item | null;
  onPick: (piece: Item | null) => void;
}) {
  const t = useTranslations('suggest.baseItem');
  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent aria-describedby={undefined} onCloseAutoFocus={onCloseAutoFocus} className="max-h-[90dvh] grid-cols-[minmax(0,1fr)] sm:max-w-xl">
        <DialogHeader><DialogTitle>{t('dialogTitle')}</DialogTitle></DialogHeader>
        <PieceChooser
          selectedIds={new Set(piece ? [piece.id] : [])}
          onToggle={(item) => {
            onPick(item.id === piece?.id ? null : item);
            onClose();
          }}
          heightClass="h-[min(26rem,55dvh)]"
        />
      </DialogContent>
    </Dialog>
  );
}
