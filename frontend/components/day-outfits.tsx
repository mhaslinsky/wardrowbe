'use client';

import { OutfitPreview } from '@/components/outfit-preview';
import { useState, useEffect, useRef } from 'react';
import { CalendarCheck } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { useRouter } from 'next/navigation';
import { useDaySelection, useDaySuggestions, useDismissDaySuggestion, useGenerateDayOptions, useLogDayWear, loggedOutfitName } from '@/lib/hooks/use-day-outfits';
import { useInfiniteOutfits, type Outfit } from '@/lib/hooks/use-outfits';
import { useItemPages } from '@/lib/hooks/use-items';
import { useOutfitsById, useSuggestionsBetween, useWearsBefore, useWearsBetween, type WearEntry } from '@/lib/hooks/use-wears';
import { useUserToday, useUserProfile } from '@/lib/hooks/use-user';
import { usePreferences } from '@/lib/hooks/use-preferences';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { slotsForType } from '@/lib/studio/canonical-order';
import type { Item } from '@/lib/types';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { UndoWearActions } from '@/components/undo-wear-actions';
import { OutfitCard } from '@/components/outfits/outfit-card';

function shiftDay(date: string, offset: number) {
  const parsed = new Date(`${date}T12:00:00Z`);
  parsed.setUTCDate(parsed.getUTCDate() + offset);
  return parsed.toISOString().slice(0, 10);
}

function canSwap(originalType: string, item: Item, selectedIds: string[]) {
  const slots = slotsForType(originalType);
  const candidateSlots = slotsForType(item.type);
  const sameSlot = slots.length > 0
    ? slots.length === candidateSlots.length && slots.every((slot) => candidateSlots.includes(slot))
    : originalType === item.type;
  return sameSlot && item.status === 'ready' && !item.is_archived && !item.needs_wash && !selectedIds.includes(item.id);
}

function SwapPicker({ outfit, onConfirm }: { outfit: Outfit; onConfirm: (ids: string[]) => void }) {
  const t = useTranslations('outfits.day');
  const common = useTranslations('common');
  const typeLabel = useTypeLabel();
  const [ids, setIds] = useState(outfit.items.map((item) => item.id));
  const [pageCount, setPageCount] = useState(1);
  const wardrobe = useItemPages({ needs_wash: false, is_archived: false }, pageCount, 100);
  const hasMore = wardrobe.hasMore && !wardrobe.lastPageEmpty;
  const loading = wardrobe.isLoading || wardrobe.isFetching || hasMore;
  // Cached pages can leave fetch flags unchanged, so progress follows page counts.
  useEffect(() => {
    if (hasMore && wardrobe.loadedPages === pageCount && !wardrobe.isLoading && !wardrobe.isFetching && !wardrobe.isError) {
      setPageCount((count) => count === wardrobe.loadedPages ? count + 1 : count);
    }
  }, [hasMore, pageCount, wardrobe.loadedPages, wardrobe.isLoading, wardrobe.isFetching, wardrobe.isError]);
  return <div className="space-y-3">
    {outfit.items.map((piece, index) => <label key={piece.id} className="block space-y-1">
      <span>{piece.name || typeLabel(piece.type)}</span>
      <select className="block w-full rounded border bg-background p-2" value={ids[index]} onChange={(event) => {
        const nextIds = [...ids];
        nextIds[index] = event.target.value;
        setIds(nextIds);
      }}>
        <option value={piece.id}>{piece.name || typeLabel(piece.type)}</option>
        {wardrobe.items.filter((item) => canSwap(piece.type, item, ids.filter((_, position) => position !== index)))
          .filter((item) => item.id !== piece.id)
          .sort((first, second) => (first.name || typeLabel(first.type)).localeCompare(second.name || typeLabel(second.type)))
          .map((item) => <option key={item.id} value={item.id}>{item.name || typeLabel(item.type)}</option>)}
      </select>
    </label>)}
    {wardrobe.isError ? <p role="alert">{common('unexpectedError')}</p> : loading && <p role="status">{common('loading')}</p>}
    <Button disabled={loading || wardrobe.isError || ids.every((id, index) => id === outfit.items[index].id)} onClick={() => onConfirm(ids)}>{t('wore')}</Button>
  </div>;
}

interface WearActionsProps {
  outfit: Outfit;
  date: string;
  disabled?: boolean;
  suggestionId?: string;
  // A card that shows one past wear logs those pieces, not the outfit's current ones.
  sendPieces?: boolean;
  dismissAction?: (pending: boolean) => React.ReactNode;
  onSuccess?: (outfit: Outfit) => void;
  onPendingChange?: (pending: boolean) => void;
}

export function WearActions(props: WearActionsProps) {
  return <DayWearActions key={`${props.outfit.id}:${props.date}`} {...props} />;
}

function DayWearActions({ outfit, date, suggestionId, sendPieces, disabled = false, onSuccess, onPendingChange, dismissAction }: WearActionsProps) {
  const t = useTranslations('outfits.day');
  const router = useRouter();
  const today = useUserToday();
  const { data: profile } = useUserProfile();
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);
  const wear = useLogDayWear();
  const [swap, setSwap] = useState(false);
  const [notice, setNotice] = useState('');
  const unavailable = !profile || disabled || date > today() || wear.isPending || !outfit.items.length;
  const log = async (itemIds?: string[]) => {
    if (unavailable) return;
    setNotice('');
    onPendingChange?.(true);
    try {
      const result = await wear.mutateAsync({ outfitId: outfit.id, date, itemIds, ...(suggestionId ? { suggestionId } : {}) });
      if (!active.current) return;
      setSwap(false);
      setNotice(t('logged'));
      if ('outfit_id' in result) {
        if (itemIds && result.outfit_id !== outfit.id) router.push(`/dashboard/outfits/${result.outfit_id}`);
      } else {
        onSuccess?.(result);
      }
    } catch (error) {
      if (!active.current) return;
      try {
        const name = await loggedOutfitName(error);
        if (!active.current) return;
        setNotice(name ? t('alreadyLogged', { name }) : t('failed'));
      } catch { if (active.current) setNotice(t('failed')); }
    } finally { onPendingChange?.(false); }
  };
  return <div className="space-y-2">
    <div className="flex items-center gap-1">
      <Button size="sm" className="px-2 text-xs" disabled={unavailable} onClick={() => log(sendPieces ? outfit.items.map((item) => item.id) : undefined)}>{t('wore')}</Button>
      <Button size="sm" className="px-2 text-xs" variant="outline" disabled={unavailable} onClick={() => setSwap(true)}>{t('swap')}</Button>
      {dismissAction?.(wear.isPending)}
    </div>
    {notice && <p role="status">{notice}</p>}
    <Dialog open={swap} onOpenChange={setSwap}><DialogContent>
      <DialogHeader><DialogTitle>{t('swap')}</DialogTitle></DialogHeader>
      {swap && <SwapPicker key={outfit.id} outfit={outfit} onConfirm={(ids) => { if (!wear.isPending) log(ids); }} />}
    </DialogContent></Dialog>
  </div>;
}

function WornOutfits({ wears, date, choices, disabled, onNotice }: { wears: WearEntry[]; date: string; choices: Outfit[]; disabled: boolean; onNotice: (message: string) => void }) {
  const t = useTranslations('outfits.day');
  return <div className="space-y-3">
    <h3 className="font-semibold">{t('worn')}</h3>
    <div className="grid gap-4 grid-cols-[repeat(auto-fill,minmax(min(100%,18rem),1fr))]">
      {wears.map(({ wear_id, outfit }) => <Card key={wear_id}><CardContent className="p-3 space-y-3">
        <OutfitPreview key={outfit.id} outfitId={outfit.id} cardImageUrl={outfit.card_image_url} cardImageIsPreview={outfit.card_image_choice === 'preview'}><OutfitCard outfit={outfit} hideWashWarnings showRating /></OutfitPreview>
        {/* Replacing needs a free day, so it is offered only when this undo leaves none. */}
        <UndoWearActions outfit={outfit} wearId={wear_id} date={date} choices={choices} canReplace={wears.length === 1} disabled={disabled} onNotice={onNotice} />
      </CardContent></Card>)}
    </div>
  </div>;
}

export function DayOutfits({ date: controlledDate, onDateChange }: { date?: string; onDateChange?: (date: string | null) => void } = {}) {
  const t = useTranslations('outfits.day');
  const common = useTranslations('common');
  const [notice, setNotice] = useState({ date: '', message: '' });
  const locale = useLocale();
  const selection = useDaySelection();
  const { today, ready } = selection;
  const date = controlledDate ?? selection.date;
  const setDate = onDateChange ?? selection.setDate;
  const day = useWearsBetween(date, date);
  const saved = useInfiniteOutfits({ is_lookbook: true, owned_only: true });
  const past = useWearsBefore(date);
  const tomorrow = shiftDay(today, 1);
  const canSuggest = date === today || date === tomorrow;
  const suggestions = useDaySuggestions(date, ready && canSuggest);
  const dismiss = useDismissDaySuggestion();
  const { data: preferences } = usePreferences();
  const generate = useGenerateDayOptions();
  const wears = day.data ?? [];
  const logged = wears.length > 0;
  const suggestionCards = canSuggest ? suggestions.data ?? [] : [];
  const savedOutfits = saved.data?.pages.flatMap((page) => page.outfits) ?? [];
  const replacementIds = new Set(wears.map(({ outfit }) => outfit.id));
  // Logging closes the day's suggestions, so the picker reads every one, not only the open ones.
  const daySuggested = useSuggestionsBetween(date, date, wears.length === 1);
  const offered = (daySuggested.data ?? [])
    .filter((suggestion) => suggestion.status !== 'not_today' && suggestion.occasion !== 'pairing');
  // A suggestion's pieces can differ from its outfit's in what rides along, so a choice carries them.
  const suggestedOutfits = useOutfitsById(Array.from(new Set(offered.map((suggestion) => suggestion.outfit_id))))
    .map((outfit) => {
      const proposed = offered.find((suggestion) => suggestion.outfit_id === outfit.id)?.proposed_items ?? [];
      if (!proposed.length) return outfit;
      const items = [...proposed].sort((first, second) => first.position - second.position)
        .map(({ item_id }) => outfit.items.find((item) => item.id === item_id) ?? ({ id: item_id } as Outfit['items'][number]));
      return { ...outfit, items };
    });
  const replacements = [...suggestedOutfits, ...savedOutfits].filter((outfit) => {
    if (replacementIds.has(outfit.id) || outfit.status === 'rejected' || outfit.status === 'expired') return false;
    replacementIds.add(outfit.id);
    return true;
  });
  const [year, month, dayOfMonth] = date.split('-').map(Number);
  const dateLabel = date === today ? t('today') : date === tomorrow ? t('tomorrow')
    : new Intl.DateTimeFormat(locale, { weekday: 'short', month: 'short', day: 'numeric' }).format(new Date(year, month - 1, dayOfMonth));
  const seen = new Set(wears.map(({ outfit }) => outfit.id));
  for (const { outfit } of suggestionCards) seen.add(outfit.id);
  const loadMoreButton = (query: { hasNextPage: boolean; isFetchingNextPage: boolean; fetchNextPage: () => unknown }) => query.hasNextPage && (
    <Button variant="outline" disabled={query.isFetchingNextPage} onClick={() => query.fetchNextPage()}>{common('loadMore')}</Button>
  );
  const sections = [
    { title: t('options'), query: suggestions, cards: suggestionCards.map((card) => ({ ...card, key: card.suggestionId, sendPieces: false })), empty: ready && !suggestions.isLoading && !suggestions.isError && !suggestionCards.length, loadMore: null },
    {
      title: t('saved'), query: saved,
      cards: savedOutfits.filter((outfit) => {
        if (seen.has(outfit.id) || outfit.status === 'rejected' || outfit.status === 'expired') return false;
        seen.add(outfit.id);
        return true;
      }).map((outfit) => ({ outfit, key: outfit.id, suggestionId: undefined, sendPieces: false })),
      empty: saved.data?.pages[0]?.total === 0,
      loadMore: loadMoreButton(saved),
    },
    {
      title: t('past'), query: past,
      cards: (past.data?.pages.flatMap((page) => page.wears) ?? [])
        .map(({ wear_id, outfit }) => ({ outfit, key: wear_id, suggestionId: undefined, sendPieces: true })),
      empty: past.data?.pages[0]?.total === 0,
      loadMore: loadMoreButton(past),
    },
  ];
  return <section className="space-y-4">
    <div className="flex items-center gap-1 sm:gap-3">
      <h2 className="mr-auto text-base font-semibold sm:text-xl">{t('title')}</h2>
      <Button size="icon" className="h-8 w-8 shrink-0" variant="outline" disabled={!ready} onClick={() => setDate(shiftDay(date, -1))} aria-label={t('previous')}>←</Button>
      <span className="whitespace-nowrap text-sm">{dateLabel}</span>
      <Button size="icon" className="h-8 w-8 shrink-0" variant="outline" disabled={!ready || date >= tomorrow} onClick={() => setDate(shiftDay(date, 1))} aria-label={t('next')}>→</Button>
      <Button size="icon" className="h-8 w-8 shrink-0" variant="ghost" disabled={!ready} onClick={() => setDate(null)} aria-label={t('today')}><CalendarCheck className="h-4 w-4" /></Button>
    </div>
    {notice.date === date && notice.message && <p role="status">{notice.message}</p>}
    {day.isLoading && <p role="status">{common('loading')}</p>}
    {day.isError && <p role="alert">{t('failed')}</p>}
    {logged && <WornOutfits key={date} wears={wears} date={date} choices={replacements} disabled={!ready} onNotice={(message) => setNotice({ date, message })} />}
    {canSuggest && <Button disabled={!ready || logged || generate.isPending || day.isLoading || day.isError || suggestions.isLoading || suggestions.isError} onClick={() => generate.mutate({ date, occasion: preferences?.default_occasion || 'casual' })}>{t('generate')}</Button>}
    {generate.isError && <p role="alert">{t('generateFailed')}</p>}
    {sections.map(({ title, query, cards, empty, loadMore }) => <div key={title} className="space-y-3">
      <h3 className="font-semibold">{title}</h3>
      {query.isLoading && <p role="status">{common('loading')}</p>}
      {query.isError && <p role="alert">{t('failed')}</p>}
      {empty && <p>{t('empty')}</p>}
      <div className="grid gap-4 grid-cols-[repeat(auto-fill,minmax(min(100%,18rem),1fr))]">
        {cards.map(({ outfit, key, suggestionId, sendPieces }) => <Card key={key}><CardContent className="p-3 space-y-3">
          <OutfitPreview key={outfit.id} outfitId={outfit.id} cardImageUrl={outfit.card_image_url} cardImageIsPreview={outfit.card_image_choice === 'preview'}><OutfitCard outfit={outfit} showRating /></OutfitPreview>
          <WearActions outfit={outfit} date={date} suggestionId={suggestionId} sendPieces={sendPieces} disabled={!ready || (suggestionId !== undefined && dismiss.isPending)} dismissAction={suggestionId ? (wearPending) => <>
            <Button size="sm" className="px-2 text-xs" variant="ghost" disabled={!ready || dismiss.isPending || wearPending} onClick={() => dismiss.mutate({ suggestionId, action: 'not-today' })}>{t('notToday')}</Button>
            <Button size="sm" className="px-2 text-xs" variant="ghost" disabled={!ready || dismiss.isPending || wearPending} onClick={() => dismiss.mutate({ suggestionId, action: 'never' })}>{t('never')}</Button>
          </> : undefined} />
        </CardContent></Card>)}
      </div>
      {loadMore}
    </div>)}
    {dismiss.isError && <p role="alert">{t('failed')}</p>}
  </section>;
}
