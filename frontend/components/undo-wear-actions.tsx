'use client';

import { useEffect, useRef, useState } from 'react';
import { useLocale, useTranslations } from 'next-intl';
import type { Outfit } from '@/lib/hooks/use-outfits';
import type { WearReply } from '@/lib/hooks/use-logged-wear';
import { useLogDayWear, useUndoDayWear, type WashedItem } from '@/lib/hooks/use-day-outfits';
import { useQueryClient } from '@tanstack/react-query';
import { api } from '@/lib/api';
import type { ItemListResponse } from '@/lib/types';
import { queryKeys } from '@/lib/hooks/query-keys';
import { useOccasionLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { replacementLabels } from '@/lib/outfits/replacement-labels';
import { DayPicture } from '@/components/look/month/day-picture';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';

// A choice that carries a suggestion is logged through it.
type Choice = Outfit & { choiceKey?: string; suggestionId?: string };

function ReplacementPicker({ wornOutfitId, choices, pending, failed, disabled, onChoose }: { wornOutfitId: string; choices: Choice[]; pending?: boolean; failed?: boolean; disabled: boolean; onChoose: (choice: Choice) => void }) {
  const t = useTranslations('outfits.day');
  const common = useTranslations('common');
  const occasionLabel = useOccasionLabel();
  const typeLabel = useTypeLabel();
  const locale = useLocale();
  const queryClient = useQueryClient();
  const [wardrobe, setWardrobe] = useState<{ items: ItemListResponse['items']; loading: boolean; failed: boolean }>({ items: [], loading: true, failed: false });
  useEffect(() => {
    let active = true;
    const load = async () => {
      const items: ItemListResponse['items'] = [];
      let page = 1;
      try {
        while (active) {
          const result = await queryClient.fetchQuery({
            queryKey: queryKeys.items.list({ is_archived: false, status: 'ready' }, page, 100),
            staleTime: 0,
            retry: false,
            queryFn: () => api.get<ItemListResponse>('/items', {
              params: { is_archived: 'false', status: 'ready', page: String(page), page_size: '100' },
            }),
          });
          items.push(...result.items);
          if (!result.has_more) {
            if (active) setWardrobe({ items, loading: false, failed: false });
            return;
          }
          if (!result.items.length) throw new Error('Incomplete item page');
          page += 1;
        }
      } catch {
        if (active) setWardrobe({ items: [], loading: false, failed: true });
      }
    };
    void load();
    return () => { active = false; };
  }, [queryClient]);
  const loading = wardrobe.loading || !!pending;
  const readyIds = new Set(wardrobe.items.filter((item) => !item.is_archived && item.status === 'ready').map((item) => item.id));
  const availableChoices = choices.filter((choice) => choice.items.length > 0 && choice.items.every((item) => readyIds.has(item.id)));
  const labels = replacementLabels(availableChoices, wornOutfitId, {
    occasion: occasionLabel,
    type: typeLabel,
    list: (names) => new Intl.ListFormat(locale, { type: 'unit', style: 'short' }).format(names),
    withPieces: (name, pieces) => t('choiceWithPieces', { name, pieces }),
    numbered: (label, number) => t('choiceNumbered', { label, number }),
  });
  return <div className="max-h-[60vh] overflow-y-auto space-y-2">
    {loading && <p role="status">{common('loading')}</p>}
    {!loading && wardrobe.failed && <p role="alert">{t('failed')}</p>}
    {!loading && !wardrobe.failed && failed && <p role="alert">{t('failed')}</p>}
    {!loading && !wardrobe.failed && !failed && !availableChoices.length && <p>{t('empty')}</p>}
    {!loading && !wardrobe.failed && availableChoices.map((choice, index) =>
      <Button key={choice.choiceKey ?? choice.id} variant="outline" className="h-auto min-h-11 w-full justify-start gap-3 whitespace-normal p-2 text-left" disabled={disabled} onClick={() => onChoose(choice)}>
        <DayPicture outfit={choice} fit="contain" className="h-20 w-[3.75rem] shrink-0" />{labels[index]}
      </Button>)}
  </div>;
}

interface WashedProps {
  items: Pick<WashedItem, 'id' | 'name'>[]; disabled: boolean; pending: boolean; onConfirm: (ids: string[]) => void; onClose: () => void;
}

/** Which of the pieces washed since the wear should lose that wash too. Each opening starts afresh. */
export function WashedQuestion(props: WashedProps) {
  return props.items.length ? <WashedDialog {...props} /> : null;
}

function WashedDialog({ items, disabled, pending, onConfirm, onClose }: WashedProps) {
  const t = useTranslations('outfits.day');
  const common = useTranslations('common');
  const wardrobe = useTranslations('wardrobe.ai.queue');
  const [unchecked, setUnchecked] = useState<string[]>([]);
  const checked = items.map((item) => item.id).filter((id) => !unchecked.includes(id));
  return <Dialog open onOpenChange={(open) => { if (!open && !pending) onClose(); }}><DialogContent>
    <DialogHeader><DialogTitle>{t('washedSince')}</DialogTitle></DialogHeader>
    {items.map((item) => <label key={item.id} className="flex items-center gap-2">
      <input type="checkbox" disabled={pending} checked={checked.includes(item.id)} onChange={(event) => setUnchecked((ids) => event.target.checked ? ids.filter((id) => id !== item.id) : [...ids, item.id])} />
      {item.name || wardrobe('unnamedItem')}
    </label>)}
    <Button className="min-h-11" disabled={disabled} onClick={() => onConfirm(checked)}>{common('confirm')}</Button>
  </DialogContent></Dialog>;
}

export function UndoWearActions({ outfit, wearId, date, choices, choicesPending, choicesFailed, onReplaceOpen, canReplace = true, undoClassName, disabled, onNotice, onLogged }: {
  outfit: Outfit; wearId: string; date: string; choices: Choice[]; choicesPending?: boolean; choicesFailed?: boolean; onReplaceOpen?: (open: boolean) => void; canReplace?: boolean; disabled?: boolean; onNotice: (message: string) => void;
  /** Called with the wear that Replace logs. */
  onLogged?: (reply: WearReply) => void;
  /** Draws Undo as a plain word in this style. */
  undoClassName?: string;
}) {
  const t = useTranslations('outfits.day');
  const undo = useUndoDayWear();
  const wear = useLogDayWear();
  const busy = useRef(false);
  const [pending, setPending] = useState(false);
  const [replaceOpen, setReplaceOpen] = useState(false);
  const [replacement, setReplacement] = useState<Choice>();
  const [items, setItems] = useState<WashedItem[]>([]);
  const unavailable = disabled || pending;
  useEffect(() => { onReplaceOpen?.(replaceOpen); }, [replaceOpen, onReplaceOpen]);

  const run = async (chosen?: Choice, washedItemIds?: string[]) => {
    if (disabled || busy.current) return;
    busy.current = true;
    setPending(true);
    setReplacement(chosen);
    onNotice('');
    let undone = false;
    let stale = false;
    try {
      const result = await undo.mutateAsync({ outfitId: outfit.id, wearId, washedItemIds });
      if ('washedItems' in result) {
        setItems(result.washedItems);
        setReplaceOpen(false);
        return;
      }
      undone = true;
      stale = result.learning_stale;
      setItems([]);
      setReplaceOpen(false);
      if (chosen) {
        const saved = await wear.mutateAsync(chosen.suggestionId
          ? { outfitId: chosen.id, date, suggestionId: chosen.suggestionId }
          : { outfitId: chosen.id, date, itemIds: chosen.items.map((item) => item.id) });
        onLogged?.(saved);
      }
      onNotice(stale ? t('learningStale') : chosen ? t('logged') : t('undone'));
    } catch {
      setItems([]);
      setReplaceOpen(false);
      onNotice(undone ? t(stale ? 'replaceFailedStale' : 'replaceFailed') : t('failed'));
    } finally {
      busy.current = false;
      setPending(false);
    }
  };

  return <>
    <div className="flex items-center gap-1">
      {undoClassName
        ? <button type="button" className={undoClassName} disabled={unavailable} onClick={() => run()}>{t('undo')}</button>
        : <Button size="sm" className="px-2 text-xs" disabled={unavailable} onClick={() => run()}>{t('undo')}</Button>}
      {canReplace && <Button size="sm" className="px-2 text-xs" variant="outline" disabled={unavailable} onClick={() => setReplaceOpen(true)}>{t('replace')}</Button>}
    </div>
    <Dialog open={replaceOpen} onOpenChange={(open) => { if (!pending) setReplaceOpen(open); }}><DialogContent>
      <DialogHeader><DialogTitle>{t('replace')}</DialogTitle></DialogHeader>
      {replaceOpen && <ReplacementPicker wornOutfitId={outfit.id} choices={choices} pending={choicesPending} failed={choicesFailed} disabled={!!unavailable} onChoose={(choice) => run(choice)} />}
    </DialogContent></Dialog>
    <WashedQuestion items={items} disabled={!!unavailable} pending={pending} onConfirm={(ids) => run(replacement, ids)} onClose={() => { setItems([]); setReplacement(undefined); }} />
  </>;
}
