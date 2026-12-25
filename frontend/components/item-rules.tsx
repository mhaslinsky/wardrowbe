'use client';

import { useEffect, useId, useRef, useState } from 'react';
import Image from 'next/image';
import { Link2, X } from 'lucide-react';
import { useTranslations } from 'next-intl';

import { PieceChooser } from '@/components/look/day/piece-picker';
import { clothesClass } from '@/components/look/tile';
import { WordRow } from '@/components/look/word-row';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { ApiError } from '@/lib/api';
import { garmentImageUrl } from '@/lib/garment-image';
import { useAddItemRule, useItemRules, useRemoveItemRule, type ItemRule, type NewRule, type RuleKind } from '@/lib/hooks/use-item-rules';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { placeOf } from '@/lib/studio/canonical-order';
import { cn } from '@/lib/utils';

const REFUSALS: Record<string, string> = {
  RULE_EXISTS: 'exists',
  RULE_CONFLICT: 'conflict',
  RULE_TARGET_NOT_OWNED: 'notOwned',
  RULE_PIECE_NOT_OWNED: 'notOwned',
};

const refusalCode = (error: unknown) => (error instanceof ApiError
  ? (error.data as { detail?: { error_code?: string } } | null)?.detail?.error_code
  : undefined);

function useProblem() {
  const t = useTranslations('wardrobe.itemDetail.rules');
  return (error: unknown) => {
    const refusal = REFUSALS[refusalCode(error) ?? ''];
    return refusal ? t(`refusals.${refusal}`) : t('saveError');
  };
}

function RulePicker({ itemId, rules, onClose, onLateProblem, onCloseAutoFocus }: {
  itemId: string;
  rules: ItemRule[];
  onClose: () => void;
  /** Why a save was refused after this picker was closed. */
  onLateProblem: (problem: string) => void;
  onCloseAutoFocus: (event: Event) => void;
}) {
  const t = useTranslations('wardrobe.itemDetail.rules');
  const typeLabel = useTypeLabel();
  const problemOf = useProblem();
  const add = useAddItemRule();
  const [kind, setKind] = useState<RuleKind>('with');
  const [problem, setProblem] = useState<string | null>(null);
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => { here.current = false; };
  }, []);
  const choose = async (target: NewRule['target']) => {
    if (add.isPending) return;
    setProblem(null);
    try {
      await add.mutateAsync({ itemId, kind, target });
      // Another picker may be open by now.
      if (here.current) onClose();
    } catch (error) {
      (here.current ? setProblem : onLateProblem)(problemOf(error));
    }
  };
  const own = rules.filter((rule) => !rule.theirs && rule.kind === kind);

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        aria-describedby={undefined}
        onCloseAutoFocus={onCloseAutoFocus}
        className="max-h-[90dvh] grid-cols-[minmax(0,1fr)] gap-2 overflow-y-auto p-4 sm:max-w-xl [&>button]:right-1 [&>button]:top-1 [&>button]:flex [&>button]:h-11 [&>button]:w-11 [&>button]:items-center [&>button]:justify-center"
      >
        <DialogHeader><DialogTitle className="pr-10 text-left">{t('add')}</DialogTitle></DialogHeader>
        <WordRow
          label={t('add')}
          words={[{ key: 'with', name: t('with') }, { key: 'never', name: t('never') }]}
          current={kind}
          onChoose={(next) => { setKind(next as RuleKind); setProblem(null); }}
        />
        {problem && <p role="alert" className="text-sm text-destructive">{problem}</p>}
        <PieceChooser
          forRules
          withoutId={itemId}
          selectedIds={new Set(own.flatMap((rule) => rule.piece?.id ?? []))}
          onToggle={(piece) => void choose({ target_item_id: piece.id })}
          typeAction={(type) => (
            <Button variant="outline" className="h-auto min-h-11 w-full whitespace-normal" onClick={() => void choose({ target_type: type })}>
              {t('anyType', { type: typeLabel(type) })}
            </Button>
          )}
          heightClass="h-[min(24rem,42dvh)]"
        />
      </DialogContent>
    </Dialog>
  );
}

function RuleRow({ rule, onRemove }: { rule: ItemRule; onRemove: () => void }) {
  const t = useTranslations('wardrobe.itemDetail.rules');
  const typeLabel = useTypeLabel();
  const name = useRuleName()(rule);
  const picture = rule.piece && garmentImageUrl(rule.piece, 'small');
  const notes = [
    rule.piece_archived && t('archived'),
    rule.theirs && (rule.target_type
      ? t('theirsForType', { type: t('anyType', { type: typeLabel(rule.target_type) }) })
      : t('theirs')),
  ].filter(Boolean);
  return (
    <li className="flex min-h-11 items-center gap-3">
      {rule.piece && (
        <span className={cn('relative block h-11 w-11 shrink-0 bg-plate', rule.piece_archived && 'opacity-60')}>
          {picture && <Image src={picture} alt="" fill sizes="44px" className={cn(clothesClass(picture), 'object-contain p-0.5')} />}
        </span>
      )}
      <span className="min-w-0 flex-1 text-sm">
        <span className="line-clamp-2 break-words">{name}</span>
        {notes.length > 0 && <span className="block text-xs text-muted-foreground">{notes.join(' · ')}</span>}
      </span>
      <button
        type="button"
        // The notes tell apart two rules that name the same piece.
        aria-label={t('remove', { name: [name, ...notes].join(', ') })}
        onClick={onRemove}
        className="flex h-11 w-11 shrink-0 items-center justify-center text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
      >
        <X aria-hidden className="h-4 w-4" />
      </button>
    </li>
  );
}

function useRuleName() {
  const t = useTranslations('wardrobe.itemDetail.rules');
  const typeLabel = useTypeLabel();
  return ({ piece, target_type }: ItemRule) => (piece
    ? piece.name || typeLabel(piece.type)
    : t('anyType', { type: typeLabel(target_type ?? '') }));
}

/** "Wear with" targets worn in the same place, of which one is enough. */
function alternatives(rules: ItemRule[]): ItemRule[][] {
  const places = new Map<string, ItemRule[]>();
  for (const rule of rules) {
    const place = placeOf(rule.piece?.type ?? rule.target_type ?? '');
    places.set(place, [...(places.get(place) ?? []), rule]);
  }
  return Array.from(places.values());
}

export function ItemRules({ itemId }: { itemId: string }) {
  const t = useTranslations('wardrobe.itemDetail.rules');
  const build = useTranslations('outfits.build');
  const tc = useTranslations('common');
  const ruleName = useRuleName();
  const problemOf = useProblem();
  const headings = useId();
  const { data, error, isError, refetch } = useItemRules(itemId);
  const add = useAddItemRule();
  const remove = useRemoveItemRule();
  const [picking, setPicking] = useState(false);
  const [removed, setRemoved] = useState<ItemRule | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const start = useRef<HTMLButtonElement>(null);
  const undo = useRef<HTMLButtonElement>(null);
  // The button that was tapped is gone, and a keyboard needs somewhere to go on from.
  useEffect(() => {
    if (removed) undo.current?.focus({ preventScroll: true });
  }, [removed]);

  // Only a piece you own has rules, and a Wishlist piece can open in the same dialog.
  if (isError && refusalCode(error) === 'RULE_PIECE_NOT_OWNED') return null;
  if (!data && !isError) return <div aria-hidden className="border-t pt-2"><div className="h-11" /></div>;
  // A list that could not be read again may be wrong by now.
  const rules = isError || !data ? [] : data;

  const busy = add.isPending || remove.isPending;
  const takeOff = async (rule: ItemRule) => {
    if (busy) return;
    setProblem(null);
    try {
      await remove.mutateAsync(rule);
      setRemoved(rule);
    } catch (error) {
      // Already gone, so there is nothing to put back either.
      if (error instanceof ApiError && error.status === 404) start.current?.focus({ preventScroll: true });
      else setProblem(problemOf(error));
    }
  };
  const putBack = async (rule: ItemRule) => {
    if (busy) return;
    setProblem(null);
    const target = rule.target_type
      ? { target_type: rule.target_type }
      : { target_item_id: rule.theirs ? itemId : rule.piece!.id };
    try {
      await add.mutateAsync({ itemId: rule.item_id, kind: rule.kind, target });
      setRemoved(null);
      start.current?.focus({ preventScroll: true });
    } catch (error) {
      setProblem(problemOf(error));
    }
  };

  const listOf = (listed: ItemRule[], heading: string) => (
    <ul aria-labelledby={heading}>
      {listed.map((rule) => (
        <RuleRow key={rule.id} rule={rule} onRemove={() => void takeOff(rule)} />
      ))}
    </ul>
  );
  const wanted = alternatives(rules.filter((rule) => rule.kind === 'with'));
  const single = wanted.filter((group) => group.length === 1).flat();
  const banned = rules.filter((rule) => rule.kind === 'never');
  const label = 'text-xs text-muted-foreground';

  return (
    <div className="space-y-2 border-t pt-2">
      {isError ? (
        <button ref={start} type="button" className="min-h-11 text-left text-sm text-muted-foreground" onClick={() => void refetch()}>{t('loadError')} <span className="underline">{tc('tryAgain')}</span></button>
      ) : <div className="flex items-center justify-between gap-2">
        {rules.length > 0 && (
          <h3 className="flex items-center gap-2 text-sm font-medium">
            <Link2 aria-hidden className="h-4 w-4 text-muted-foreground" />
            {t('title')}
          </h3>
        )}
        <Button ref={start} variant="outline" className="h-auto min-h-11 whitespace-normal px-3 text-xs" onClick={() => { setProblem(null); setPicking(true); }}>
          {rules.length > 0 ? t('add') : t('start')}
        </Button>
      </div>}
      {wanted.length > 0 && (
        <div>
          <p id={`${headings}-with`} className={label}>{t('with')}</p>
          {single.length > 0 && listOf(single, `${headings}-with`)}
          {wanted.map((group, position) => group.length > 1 && (
            <div key={group[0].id}>
              <p id={`${headings}-any-${position}`} className={cn(label, 'pt-1')}>{t('anyOne')}</p>
              {listOf(group, `${headings}-any-${position}`)}
            </div>
          ))}
        </div>
      )}
      {banned.length > 0 && (
        <div>
          <p id={`${headings}-never`} className={label}>{t('never')}</p>
          {listOf(banned, `${headings}-never`)}
        </div>
      )}
      <div className={cn('flex items-center gap-2 text-sm', !removed && 'sr-only')}>
        <p role="status" className="min-w-0 break-words text-muted-foreground">{removed && t('removed', { name: ruleName(removed) })}</p>
        {removed && (
          <button ref={undo} type="button" className="min-h-11 min-w-11 shrink-0 px-1 underline underline-offset-4" onClick={() => void putBack(removed)}>
            {build('undo')}
          </button>
        )}
      </div>
      {problem && <p role="alert" className="text-sm text-destructive">{problem}</p>}
      {picking && (
        <RulePicker
          itemId={itemId}
          rules={rules}
          onClose={() => setPicking(false)}
          onLateProblem={setProblem}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            start.current?.focus({ preventScroll: true });
          }}
        />
      )}
    </div>
  );
}
