'use client';

import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import Image from 'next/image';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useQueries, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { useTranslations } from 'next-intl';
import { AlertCircle, AlertTriangle, Loader2, X } from 'lucide-react';
import { toast } from 'sonner';

import { clothesClass } from '@/components/look/tile';
import { Button } from '@/components/ui/button';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { ActionBar, type BarAction } from '@/components/look/action-bar';
import { ScreenTitle } from '@/components/look/screen-title';
import { boardReducer, blockedByPin, EMPTY_BOARD, pinnedTwin, pinOf, rowPiece, extrasOf, owedBottom, visibleRows, type Board, type BoardAction } from '@/components/look/build/board';
import { ADD_BELOW, coversBottom, isBelowKind, toPiece, type BuildPiece, type Row } from '@/components/look/build/pieces';
import { cameFromPlan, planDay, planPath } from '@/components/look/plan/plan-day';
import { usePlanProblem } from '@/components/look/plan/use-plan-problem';
import { cutShort, HintPlace } from '@/components/look/build/hint-place';
import { useHint, type Hint } from '@/components/look/build/use-hint';
import { SaveSheet } from '@/components/look/build/save-sheet';
import { SwipeRow } from '@/components/look/build/swipe-row';
import { TryLines, TryPicture } from '@/components/look/build/try-view';
import { TypeView, type Kind } from '@/components/look/build/type-view';
import { useTryOn } from '@/components/look/build/use-try-on';
import { useCover, usePhoneWidth } from '@/components/look/use-cover';
import { useVisualViewport } from '@/components/look/build/use-visual-viewport';
import { CloneToLookbookDialog } from '@/components/shared/clone-to-lookbook-dialog';
import { api, ApiError, getErrorMessage } from '@/lib/api';
import { garmentImageUrl } from '@/lib/garment-image';
import { queryKeys } from '@/lib/hooks/query-keys';
import { usePlanOutfit } from '@/lib/hooks/use-day-outfits';
import { useLoggedWear } from '@/lib/hooks/use-logged-wear';
import { useOutfit } from '@/lib/hooks/use-outfits';
import { useOutfitName } from '@/lib/hooks/use-outfit-name';
import { useOutfitRecord } from '@/lib/hooks/use-outfit-record';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { useCreateStudioOutfit, usePatchOutfit } from '@/lib/hooks/use-studio';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { useUserToday } from '@/lib/hooks/use-user';
import { clearDraft, loadDraft, saveDraft, type StudioDraft } from '@/lib/studio/draft-storage';
import { computeEditLoadPhase } from '@/lib/studio/edit-load';
import { isSameOutfitError, isWornImmutableError } from '@/lib/studio/errors';
import type { Item } from '@/lib/types';
import { cn } from '@/lib/utils';

// With less height than this, the line for a hint would leave the matches above a phone's keyboard no room.
const HINT_HEIGHT = 440;

const isGone = (error: unknown) => error instanceof ApiError && error.status === 404;
const itemQuery = (id: string) => ({
  queryKey: queryKeys.item(id),
  queryFn: () => api.get<Item>(`/items/${id}`),
  retry: false,
  meta: { toastsOwnErrors: true },
});

type LineWords = { whole: string; short: string };
function Words({ whole, short }: LineWords) {
  return whole === short ? whole : <><span className="sr-only">{whole}</span><span aria-hidden>{short}</span></>;
}

export default function StudioEditorPage() {
  const params = useSearchParams();
  const editId = params.get('edit') || undefined;
  const fromId = editId ? undefined : params.get('from') || undefined;
  const id = useSession().data?.user?.id;
  // A session that is gone for a moment keeps the last account, and with it the edits.
  const [account, setAccount] = useState({ id, changes: 0 });
  if (id && id !== account.id) setAccount({ id, changes: account.changes + (account.id ? 1 : 0) });
  // Keyed so that nothing started for one outfit or account, such as a draft, lands on another.
  return <StudioEditor key={`${account.changes}:${editId ?? `new:${fromId ?? ''}`}`} editId={editId} fromId={fromId} planFor={params.get('day')} owner={id ?? account.id} />;
}

function StudioEditor({ editId, fromId, planFor, owner }: { editId?: string; fromId?: string; planFor: string | null; owner?: string }) {
  const t = useTranslations('outfits.new');
  const to = useTranslations('outfits');
  const tb = useTranslations('outfits.build');
  const tc = useTranslations('common');
  const tp = useTranslations('outfits.preview');
  const typeLabel = useTypeLabel();
  const router = useRouter();
  const isEditMode = !!editId;
  // The outfit whose pieces fill the rows. A stored draft is then neither read nor written.
  const sourceId = editId ?? fromId;

  const [board, dispatch] = useReducer(boardReducer, EMPTY_BOARD);
  const { items, name, occasion } = board.studio;
  // Undefined until storage has been read, null once there is nothing to restore.
  const [draft, setDraft] = useState<StudioDraft | null | undefined>(undefined);
  const [editLoaded, setEditLoaded] = useState(false);
  const [saveOpen, setSaveOpen] = useState(false);
  // Null while the rows are shown.
  const [typing, setTyping] = useState<{ start: Kind | null } | null>(null);
  const [replaced, setReplaced] = useState<{ before: Board; after: string; words: LineWords } | null>(null);
  const [refused, setRefused] = useState<{ words: LineWords; pieces: string } | null>(null);
  const viewport = useVisualViewport();
  const screen = useRef<HTMLDivElement>(null);
  const tryOn = useTryOn(items.map((item) => item.id), occasion);
  const hints = useHint(items);
  // The picture stands in for the rows or the typing box until it is closed.
  const typingShown = tryOn.shown ? null : typing;
  const covering = usePhoneWidth() && !!typingShown;
  // A phone turned sideways with its keyboard up.
  const short = covering && !!viewport && viewport.height < 300;
  const hintFits = !covering || !viewport || viewport.height >= HINT_HEIGHT;
  // Null until the person chooses one or clears it.
  const [chosenDay, setDay] = useState<string | null>(null);
  const [ticked, setTicked] = useState(false);
  // Starting over remounts the rows, so none of them keeps a piece from the old outfit.
  const [round, setRound] = useState(0);
  const [wornConflictOpen, setWornConflictOpen] = useState(false);
  const [cloneDialogOpen, setCloneDialogOpen] = useState(false);
  // Whatever is open above the typing screen is never covered.
  useCover(screen, covering && !saveOpen && !wornConflictOpen && !cloneDialogOpen);

  const createMutation = useCreateStudioOutfit();
  const patchMutation = usePatchOutfit();
  const planMutation = usePlanOutfit();
  const { logged } = useLoggedWear('/dashboard/outfits/new');
  const planProblem = usePlanProblem();
  const getUserToday = useUserToday();
  const askedDay = planDay(planFor, getUserToday());
  const day = chosenDay ?? askedDay ?? '';
  // Nothing has been worn yet on a day to come.
  const worn = ticked && day <= getUserToday();
  const { status } = useSession();
  useSetTokenIfAvailable();
  const outfitName = useOutfitName({ open: saveOpen && !isEditMode, owner, items, name });

  const {
    data: editOutfit,
    isLoading: editLoading,
    isError: editIsError,
    error: editError,
    refetch: refetchEdit,
  } = useOutfit(sourceId);
  const { data: record } = useOutfitRecord(isEditMode ? editOutfit?.id : undefined);
  const editErrorStatus = editError instanceof ApiError ? editError.status : null;

  useEffect(() => {
    if (!sourceId || editLoaded || !editOutfit) return;
    dispatch({
      type: 'LOAD',
      items: editOutfit.items.map(toPiece),
      // A new outfit gets a name of its own.
      name: isEditMode ? editOutfit.name ?? '' : '',
      occasion: editOutfit.occasion ?? null,
    });
    setEditLoaded(true);
  }, [editOutfit, editLoaded, isEditMode, sourceId]);

  // Once: reading storage again would cover the screen while the person is building.
  const restored = useRef(false);
  useEffect(() => {
    if (sourceId || status === 'loading' || restored.current) return;
    restored.current = !!owner;
    // Built while the account was still unknown: that stays, and is saved over the stored draft.
    if (board.touched) return;
    const stored = owner ? loadDraft(owner) : null;
    setDraft(stored && (stored.items.length > 0 || stored.pins?.length) ? stored : null);
  }, [sourceId, owner, status, board.touched]);

  // One request per piece, so that a drafted piece is found however far down the wardrobe it is.
  const drafted = useQueries({
    queries: (draft?.items ?? []).map((id) => ({
      queryKey: queryKeys.item(id),
      queryFn: () => api.get<Item>(`/items/${id}`),
      enabled: status !== 'loading',
      retry: false,
      // A piece that is gone is dropped without a word; other failures get the screen below.
      meta: { toastsOwnErrors: true },
    })),
  });
  const draftFailed = !!draft && drafted.some((query) => query.isError && !isGone(query.error));
  const draftReady = !!draft && drafted.every((query) => query.data || isGone(query.error));

  useEffect(() => {
    if (!draft || !draftReady) return;
    const found = drafted
      .map((query) => query.data)
      .filter((item): item is Item => !!item)
      .map(toPiece);
    // With nothing readable the draft stays stored.
    if (found.length > 0 || draft.items.length === 0) {
      dispatch({ type: 'LOAD', items: found, name: draft.name, occasion: draft.occasion, held: draft.held, pins: draft.pins });
    }
    setDraft(null);
  }, [draft, draftReady, drafted]);

  useEffect(() => {
    if (sourceId || !board.touched || !owner) return;
    const ids = items.map((item) => item.id);
    // A bottom still owed to the outfit is kept, so that a reload brings it back.
    const owed = owedBottom(board);
    if (owed) ids.push(owed.id);
    saveDraft(owner, { items: ids, name, occasion, held: board.held, pins: board.pins });
  }, [sourceId, owner, board, items, name, occasion]);

  // Asked for piece by piece: a list page that lacks one may only be behind.
  const owned = useQueries({
    queries: items.map((item) => ({
      ...itemQuery(item.id),
      enabled: status !== 'loading',
    })),
  });
  // The pieces taken out of the outfit for having left the closet, by id.
  const [gone, setGone] = useState<Record<string, string>>({});
  const queryClient = useQueryClient();
  const sheetOpen = useRef(saveOpen);
  sheetOpen.current = saveOpen;
  const asked = useRef(new Set<string>());
  const shownItems = useRef<readonly BuildPiece[]>(items);
  shownItems.current = items;

  /** Asks the server again, as a cached answer may be from before a piece was restored. */
  const isLost = useCallback((id: string) => queryClient.fetchQuery({ ...itemQuery(id), staleTime: 0 })
    // Undefined when the server could not say.
    .then((item) => !!item.is_archived, (error) => isGone(error) || undefined), [queryClient]);
  const forget = useCallback((piece: BuildPiece) => setGone((previous) => (
    { ...previous, [piece.id]: piece.name || typeLabel(piece.type) }
  )), [typeLabel]);

  useEffect(() => {
    // A piece that leaves and comes back is asked about afresh.
    for (const answer of Array.from(asked.current)) {
      if (!items.some((piece) => answer.startsWith(`${piece.id}:`))) asked.current.delete(answer);
    }
    items.forEach((piece, position) => {
      const query = owned[position];
      // A read that failed for another reason says nothing, whatever an earlier one said.
      if (!(query.isError ? isGone(query.error) : query.data?.is_archived)) return;
      // Once for each answer, so that a failing second request does not repeat itself.
      const answer = `${piece.id}:${query.dataUpdatedAt}:${query.errorUpdatedAt}`;
      if (asked.current.has(answer)) return;
      asked.current.add(answer);
      void isLost(piece.id).then((lost) => {
        if (!lost || !shownItems.current.some((shown) => shown.id === piece.id)) return;
        dispatch({ type: 'REMOVE', id: piece.id, wait: sheetOpen.current });
        forget(piece);
      });
    });
  }, [items, owned, isLost, forget]);
  // Nothing takes the place of a lost piece behind the save sheet.
  useEffect(() => {
    if (!saveOpen) dispatch({ type: 'RETURN' });
  }, [saveOpen]);

  const known = new Map<string, { label: string; state: 'checking' | 'unchecked' | 'gone' }>(
    Object.entries(gone).map(([id, label]) => [id, { label, state: 'gone' }])
  );
  items.forEach((piece, position) => {
    const query = owned[position];
    const failed = !!query?.isError && !isGone(query.error);
    const lost = !!query?.data?.is_archived || (!!query?.isError && isGone(query.error));
    const label = piece.name || typeLabel(piece.type);
    if (failed) known.set(piece.id, { label, state: 'unchecked' });
    else if (lost) known.set(piece.id, { label, state: 'checking' });
    else known.delete(piece.id);
  });
  const namesOf = (state: 'unchecked' | 'gone') => Array.from(known.values())
    .filter((entry) => entry.state === state)
    .map((entry) => entry.label)
    .join(', ');

  const bottomHidden = !visibleRows(board).includes('bottom');
  const bottomPinned = board.pins.includes('bottom');
  const exclude = useCallback(
    (piece: BuildPiece) => piece.id in gone || (bottomPinned && coversBottom(piece)),
    [bottomPinned, gone]
  );
  const fill = useCallback((row: Row, piece: BuildPiece) => dispatch({ type: 'FILL', row, piece }), []);
  const swipe = useCallback((row: Row, piece: BuildPiece | null) => dispatch({ type: 'SWIPE', row, piece }), []);
  const pin = useCallback((row: Row) => {
    setRefused(null);
    // Undo would leave the pin on the piece that comes back.
    setReplaced(null);
    dispatch({ type: 'PIN', row });
  }, []);

  const extras = extrasOf(board);

  const idsOf = (pieces: readonly BuildPiece[]) => pieces.map((piece) => piece.id).sort().join();
  if (refused && refused.pieces !== idsOf(items)) setRefused(null);
  /** A line of words that names pieces, with long names cut short to fit it. */
  const lineWith = (pieces: readonly BuildPiece[], say: (names: string) => string): LineWords => {
    const names = pieces.map((piece) => piece.name || typeLabel(piece.type));
    return { whole: say(names.join(', ')), short: say(names.map(cutShort).join(', ')) };
  };
  const unpinFirst = (kept: BuildPiece) => lineWith([kept], (name) => tb('pinnedFirst', { name }));
  /** Puts a piece on and returns what it replaced, or null if a pin blocks it. */
  const wear = (piece: BuildPiece, action: BoardAction): BuildPiece[] | null => {
    const twin = pinnedTwin(board, piece);
    const stopped = twin ? unpinFirst(twin)
      : blockedByPin(board, piece) ? lineWith([], () => tb('bottomPinned')) : null;
    setReplaced(null);
    setRefused(stopped ? { words: stopped, pieces: idsOf(items) } : null);
    if (stopped) return null;
    const after = boardReducer(board, action).studio.items;
    const out = items.filter((kept) => !after.some((next) => next.id === kept.id));
    if (out.length > 0) {
      setReplaced({ before: board, after: idsOf(after), words: lineWith(out, (names) => tb('replaced', { names })) });
    }
    dispatch(action);
    return out;
  };
  const handleAdd = (item: Item) => {
    const piece = toPiece(item);
    const cached = queryClient.getQueryData<Item>(queryKeys.item(item.id));
    if (item.is_archived || cached?.is_archived || item.id in gone) {
      forget(piece);
      // A piece restored since can be added with the next tap.
      void isLost(item.id).then((lost) => {
        if (lost === false) setGone(({ [item.id]: _, ...rest }) => rest);
      });
      return false;
    }
    const out = wear(piece, { type: 'ADD', piece });
    if (!out) return false;
    // One pick from a button below the rows is all it was opened for; a swapped piece keeps its Undo in reach.
    if (typing?.start && out.length === 0) {
      dispatch({ type: 'SETTLE' });
      setTyping(null);
    }
    return true;
  };
  const handleHint = ({ askedBy, brokenBy }: Hint, piece: BuildPiece) => {
    if (!brokenBy) {
      wear(piece, { type: 'WEAR', piece, askedBy });
      return;
    }
    const kept = pinOf(board, brokenBy) && items.find((item) => item.id === brokenBy);
    setReplaced(null);
    setRefused(kept ? { words: unpinFirst(kept), pieces: idsOf(items) } : null);
    dispatch({ type: 'SWAP', out: brokenBy, piece });
  };
  const openTyping = (start: Kind | null) => {
    setReplaced(null);
    setRefused(null);
    setTyping({ start });
  };
  const leaveTyping = () => {
    // An outfit typed this far is kept as it is; an empty one gets the rows' first pieces.
    if (items.length > 0) dispatch({ type: 'SETTLE' });
    setReplaced(null);
    setRefused(null);
    setTyping(null);
  };
  const refusal = refused && (
    <p role="status" className="px-4 text-label"><Words {...refused.words} /></p>
  );
  const undoLine = replaced && replaced.after === idsOf(items) ? (
    <p role="status" className="flex min-h-11 items-center gap-3 px-4 text-label text-muted-foreground">
      <Words {...replaced.words} />
      <button type="button" className="min-h-11 min-w-11 uppercase text-foreground underline" onClick={() => { dispatch({ type: 'UNDO', before: replaced.before }); setReplaced(null); }}>
        {tb('undo')}
      </button>
    </p>
  ) : null;

  // A late answer is checked against the outfit on screen now, which starting over also replaces.
  useEffect(() => () => { shownItems.current = []; }, []);
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => { here.current = false; };
  }, []);
  const handleMerge = (merged: BuildPiece[], from: readonly BuildPiece[]) => {
    if (shownItems.current !== from) return false;
    dispatch({ type: 'MERGE', items: merged, from });
    return true;
  };

  const handleStartOver = () => {
    if (owner && !sourceId) clearDraft(owner);
    dispatch({ type: 'RESET' });
    setRound((previous) => previous + 1);
    setGone({});
    setReplaced(null);
    setDay(null);
    setTicked(false);
    outfitName.reset();
    setSaveOpen(false);
    tryOn.reset();
  };

  const handleSave = async () => {
    const itemIds = items.map((item) => item.id);
    if (isEditMode && editId) {
      try {
        // The save lands on another outfit when the new pieces match one or this outfit's pieces are frozen.
        const saved = await patchMutation.mutateAsync({
          // An old address can name an outfit since combined into the one that loaded.
          id: editOutfit?.id ?? editId,
          payload: { name: name.trim() || undefined, items: itemIds },
        });
        toast.success(t(saved.id === (editOutfit?.id ?? editId) ? 'outfitUpdated' : 'savedSeparately'));
        router.push(`/dashboard/outfits/${saved.id}`);
      } catch (error) {
        if (isWornImmutableError(error)) {
          setSaveOpen(false);
          setWornConflictOpen(true);
          return;
        }
        toast.error(getErrorMessage(error, t('saveError')));
      }
      return;
    }
    if (!occasion) return;
    const planned = askedDay && !worn ? planDay(day, getUserToday()) : null;
    try {
      const saved = await createMutation.mutateAsync({
        items: itemIds,
        occasion,
        name: outfitName.forSave,
        name_is_suggestion: outfitName.isSuggestion,
        // The plan below takes its place under its own rules, such as for an outfit marked Never.
        scheduled_for: planned ? null : day || (worn ? getUserToday() : null),
        mark_worn: worn,
        ...(fromId ? { starts_from: editOutfit?.id ?? fromId } : {}),
      });
      if (owner && !sourceId) clearDraft(owner);
      if (worn) logged(saved, day || getUserToday(), '/dashboard/outfits');
      toast.success(worn ? t('savedAndMarkedWorn') : t('savedToLookbook'));
      if (planned) {
        // The outfit is saved either way, so a refusal does not keep the person here.
        await planMutation.mutateAsync({ outfitId: saved.id, date: planned }).catch((error) => toast.error(planProblem(error)));
        if (!here.current) return;
        // Never a second entry for one day, nor this page, which would come back empty.
        if (cameFromPlan(planned)) router.back();
        else router.replace(planPath(planned));
        return;
      }
      router.push(worn ? '/dashboard/outfits?filter=worn' : '/dashboard/outfits?filter=my-looks');
    } catch (error) {
      const words = getErrorMessage(error, t('saveError'));
      toast.error(isSameOutfitError(error) ? tb('sameMain') : words);
    }
  };

  const lostLine = namesOf('gone') ? tb('gone', { names: namesOf('gone') }) : null;
  const uncheckedLine = namesOf('unchecked') ? tb('unchecked', { names: namesOf('unchecked') }) : null;
  const pending = isEditMode ? patchMutation.isPending : createMutation.isPending || planMutation.isPending;
  const editPhase = sourceId
    ? computeEditLoadPhase({
        isLoading: editLoading,
        isError: editIsError,
        errorStatus: editErrorStatus,
        hasData: !!editOutfit,
        editLoaded,
      })
    : 'ready';
  const restoring = !sourceId && draft !== null;
  // Worn or rated pieces are kept as they were, so the save lands on another outfit. With an
  // unbought piece the server refuses it instead.
  const separates = !!record && !items.some((item) => editOutfit?.unowned_item_ids?.includes(item.id))
    && (record.wears.length > 0 || record.rating !== null)
    && record.pieces.some((piece) => piece.counts && !items.some((item) => item.id === piece.id));

  if (editPhase === 'missing') {
    return (
      <div className="flex flex-col items-center justify-center h-[60vh] px-4 text-center">
        <AlertCircle className="h-10 w-10 text-muted-foreground mb-3" />
        <h2 className="text-lg font-semibold mb-1">{t('errors.notFound')}</h2>
        <p className="text-sm text-muted-foreground mb-4 max-w-md">{t('errors.notFoundDesc')}</p>
        <Button asChild>
          <Link href="/dashboard/outfits">{t('errors.backToOutfits')}</Link>
        </Button>
      </div>
    );
  }

  if (editPhase === 'error') {
    const isAuthError = editErrorStatus === 401 || editErrorStatus === 403;
    return (
      <div className="flex flex-col items-center justify-center h-[60vh] px-4 text-center">
        <AlertTriangle className="h-10 w-10 text-destructive mb-3" />
        <h2 className="text-lg font-semibold mb-1">{isAuthError ? t('errors.cannotEdit') : t('errors.couldNotLoad')}</h2>
        <p className="text-sm text-muted-foreground mb-4 max-w-md">
          {isAuthError ? t('errors.couldNotLoadDesc') : t('errors.genericError')}
        </p>
        <div className="flex gap-2">
          {!isAuthError && (
            <Button variant="outline" onClick={() => refetchEdit()}>
              {tc('tryAgain')}
            </Button>
          )}
          <Button asChild>
            <Link href="/dashboard/outfits">{t('errors.backToOutfits')}</Link>
          </Button>
        </div>
      </div>
    );
  }

  if (draftFailed) {
    return (
      <div className="flex flex-col items-center justify-center gap-3 h-[60vh] text-center">
        <p role="alert">{tb('draftError')}</p>
        <Button onClick={() => drafted.forEach((query) => query.isError && void query.refetch())}>{tc('tryAgain')}</Button>
        <Button variant="ghost" onClick={() => { if (owner) clearDraft(owner); setDraft(null); }}>{t('draft.startFresh')}</Button>
      </div>
    );
  }

  if (editPhase === 'loading' || restoring) {
    return (
      <div className="flex items-center justify-center h-[60vh]">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  // The try route takes only owned pieces, so a saved outfit with a wished-for one keeps its own page.
  const pageHref = isEditMode && editOutfit?.unowned_item_ids?.length && !board.touched
    ? `/dashboard/outfits/${editOutfit.id}` : undefined;
  const wished = !pageHref && items.some((item) => editOutfit?.unowned_item_ids?.includes(item.id));
  // One answer for swiping and typing alike: the outfit's own page, or a try, which may be off.
  const see: BarAction = pageHref ? { label: tb('seeOnMe'), href: pageHref } : {
    label: tryOn.pending ? tp('drawing') : tryOn.failed ? tc('tryAgain') : tb('seeOnMe'),
    onClick: tryOn.see,
    disabled: items.length === 0 || wished,
  };
  const textButton = 'flex min-h-11 shrink-0 items-center self-end px-4 font-title text-action uppercase disabled:text-muted-foreground';
  const saveButton = (
    <button type="button" className="min-h-11 min-w-11 uppercase disabled:text-muted-foreground" disabled={items.length === 0} onClick={() => setSaveOpen(true)}>
      {tb('save')}
    </button>
  );

  return (
    <div
      ref={screen}
      // On a phone typing covers the whole uncovered screen, so the box sits on the keyboard.
      style={typingShown && viewport ? ({ '--typing-height': `${viewport.height}px`, '--typing-top': `${viewport.top}px` } as React.CSSProperties) : undefined}
      className={cn(
        'flex flex-col lg:static lg:z-auto lg:-mx-6 lg:-mb-6 lg:-mt-6 lg:h-[calc(100dvh-4rem-var(--dock))] xl:-mx-10',
        typingShown
          ? 'fixed inset-x-0 top-[var(--typing-top,0px)] z-50 h-[var(--typing-height,100dvh)] bg-background pt-[env(safe-area-inset-top)] lg:pt-0'
          : '-mx-4 -mb-6 -mt-6 h-[calc(100dvh-var(--dock)-env(safe-area-inset-top))] min-h-[34rem] sm:-mx-6'
      )}
    >
      {!short && (
        <ScreenTitle
          className="min-h-14 shrink-0 px-4"
          titles={isEditMode
            ? [{ label: tb('editTitle') }, { label: tc('cancel'), href: `/dashboard/outfits/${editId}` }]
            : [{ label: tb('title') }, fromId ? { label: tc('cancel'), href: `/dashboard/outfits/${fromId}` } : { label: tb('outfits'), href: '/dashboard/outfits' }]}
          action={saveButton}
        />
      )}

      {tryOn.shown ? (
        <>
          {lostLine && <p role="status" className="shrink-0 px-4 text-center text-label">{lostLine}</p>}
          <TryPicture tryOn={tryOn} />
          <ActionBar
            first={{ label: tb('changePieces'), onClick: tryOn.close }}
            second={tryOn.preview?.stale ? { label: tryOn.pending ? tp('drawing') : tp('redraw'), onClick: tryOn.redraw, disabled: tryOn.pending, main: true } : undefined}
          />
        </>
      ) : typing ? (
        <>
          {lostLine && <p role="status" className="shrink-0 px-4 text-center text-label">{lostLine}</p>}
          {uncheckedLine && <p role="status" className="shrink-0 px-4 text-center text-label">{uncheckedLine}</p>}
          <TryLines tryOn={tryOn} />
          {wished && <p role="status" className="shrink-0 px-4 text-center text-label">{to('cards.unbought')}</p>}
          {!short && (see.href ? (
            <Link href={see.href} className={textButton}>{see.label}</Link>
          ) : (
            <button type="button" className={textButton} disabled={see.disabled} onClick={see.onClick}>{see.label}</button>
          ))}
          <TypeView
            items={items}
            pinnedRows={board.pins}
            pinnedIds={new Set(board.pins.map((row) => board.held[row] ?? ''))}
            start={typing.start}
            notice={<>{hintFits && <HintPlace hints={hints} items={items} onPick={handleHint} />}{refusal ? <div className="pt-2">{refusal}</div> : undoLine}</>}
            paused={saveOpen}
            short={short}
            onAdd={handleAdd}
            onRemove={(id) => dispatch({ type: 'REMOVE', id })}
            onBack={leaveTyping}
          />
        </>
      ) : (
      <>
      <div
        className={cn(
          'grid min-h-0 flex-1 grid-cols-1 bg-plate text-plate-foreground',
          bottomHidden && !coversBottom(rowPiece(board, 'layer')) && 'grid-rows-[206fr_412fr_100fr]',
          bottomHidden && coversBottom(rowPiece(board, 'layer')) && 'grid-rows-[382fr_236fr_100fr]',
          !bottomHidden && 'grid-rows-[206fr_176fr_236fr_100fr]'
        )}
      >
        {visibleRows(board).map((row) => (
          <SwipeRow
            key={`${row}:${round}`}
            row={row}
            current={rowPiece(board, row)}
            pinned={board.pins.includes(row)}
            unfilled={!saveOpen && board.unfilled.includes(row)}
            exclude={exclude}
            onFill={fill}
            onSwipe={swipe}
            onPin={pin}
          />
        ))}
      </div>

      {lostLine && <p role="status" className="shrink-0 bg-plate px-4 text-center text-label text-plate-foreground">{lostLine}</p>}
      {uncheckedLine && <p role="status" className="shrink-0 bg-plate px-4 text-center text-label text-plate-foreground">{uncheckedLine}</p>}

      <TryLines tryOn={tryOn} className="bg-plate text-plate-foreground" />
      {wished && <p role="status" className="shrink-0 bg-plate px-4 text-center text-label text-plate-foreground">{to('cards.unbought')}</p>}

      <HintPlace hints={hints} items={items} onPick={handleHint} refusal={refusal} notice={undoLine} className="bg-plate text-plate-foreground" />

      <div className="flex min-h-12 shrink-0 flex-wrap items-center justify-center gap-1 bg-plate px-2 text-label uppercase text-plate-foreground">
        {extras.map((item) => {
          const label = item.name || typeLabel(item.type);
          const source = garmentImageUrl(item, 'small');
          return (
            <button key={item.id} type="button" className="flex min-h-11 items-center gap-1.5 px-2" aria-label={tb('remove', { name: label })} onClick={() => dispatch({ type: 'REMOVE', id: item.id })}>
              {source && <Image src={source} alt="" width={38} height={38} className={cn(clothesClass(source), 'h-[38px] w-auto max-w-14 object-contain')} />}
              <span className="max-w-24 truncate">{label}</span>
              <X className="h-3 w-3" />
            </button>
          );
        })}
        {ADD_BELOW.filter((type) => !extras.some((item) => isBelowKind(item, type))).map((type) => (
          <button key={type} type="button" className="min-h-11 px-3 uppercase" onClick={() => openTyping(type)}>
            {tb(`add.${type}`)}
          </button>
        ))}
      </div>

      <ActionBar
        first={{ label: tb('typeAPiece'), onClick: () => openTyping(null) }}
        second={{ ...see, main: true }}
      />
      </>
      )}

      {tryOn.watchers}

      <SaveSheet
        open={saveOpen}
        onOpenChange={setSaveOpen}
        editing={isEditMode}
        items={items}
        name={isEditMode ? name : outfitName.value}
        naming={outfitName.waiting}
        occasion={occasion}
        day={day}
        worn={worn}
        today={getUserToday()}
        pending={pending}
        separates={separates}
        lost={lostLine}
        unchecked={uncheckedLine}
        checking={Array.from(known.values()).some((entry) => entry.state === 'checking')}
        onNameChange={(value) => { outfitName.touch(); dispatch({ type: 'NAME', name: value }); }}
        onOccasionChange={(value) => dispatch({ type: 'OCCASION', occasion: value })}
        onAiMerge={handleMerge}
        onDayChange={setDay}
        onWornChange={setTicked}
        onSave={handleSave}
        onStartOver={handleStartOver}
      />

      <AlertDialog open={wornConflictOpen} onOpenChange={setWornConflictOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t('worn.title')}</AlertDialogTitle>
            <AlertDialogDescription>{t('worn.description')}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t('discardChanges')}</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                setWornConflictOpen(false);
                setCloneDialogOpen(true);
              }}
            >
              {t('worn.saveAsNew')}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {isEditMode && editId && editOutfit && (
        <CloneToLookbookDialog
          open={cloneDialogOpen}
          sourceOutfitId={editOutfit.id}
          sourceOccasion={editOutfit.occasion}
          sourceName={name}
          onClose={() => setCloneDialogOpen(false)}
          onSuccess={(newId) => router.push(`/dashboard/outfits/${newId}`)}
        />
      )}
    </div>
  );
}
