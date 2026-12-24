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

// Every other type the person owns follows, so that no piece is found only under All. The picker hides underwear.
function pickerTypes(owned: readonly string[]): string[] {
  const common = new Set<string>(COMMON_TYPES);
  return [...COMMON_TYPES, ...CLOTHING_TYPE_VALUES.filter(
    (type) => owned.includes(type) && !common.has(type) && ITEM_ROLE[type] !== 'underwear',
  )];
}

export function PiecePicker({ piece, onPick, onClose, onCloseAutoFocus }: {
  onClose: () => void;
  onCloseAutoFocus: (event: Event) => void;
  piece: Item | null;
  onPick: (piece: Item | null) => void;
}) {
  const t = useTranslations('suggest.baseItem');
  const types = useTranslations('constants.types');
  const { data: owned = [] } = useItemTypes();
  const [type, setType] = useState('');
  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent aria-describedby={undefined} onCloseAutoFocus={onCloseAutoFocus} className="max-h-[90dvh] grid-cols-[minmax(0,1fr)] sm:max-w-xl">
        <DialogHeader><DialogTitle>{t('dialogTitle')}</DialogTitle></DialogHeader>
        <WordRow
          label={t('dialogTitle')}
          words={[{ key: '', name: t('all') }, ...pickerTypes(owned.map((entry) => entry.type)).map((value) => ({ key: value, name: types(value) }))]}
          current={type}
          onChoose={setType}
        />
        <ItemPicker
          key={type}
          selectedIds={new Set(piece ? [piece.id] : [])}
          onToggle={(item) => {
            onPick(item.id === piece?.id ? null : item);
            onClose();
          }}
          filterType={type || undefined}
          outfitTypesOnly
          heightClass="h-[min(26rem,55dvh)]"
        />
      </DialogContent>
    </Dialog>
  );
}
