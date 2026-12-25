import { ITEM_ROLE, placeOf } from '@/lib/studio/canonical-order';
import { INITIAL_STUDIO_STATE, studioReducer, type StudioEditorState } from '@/lib/studio/editor-state';
import { ADD_BELOW, coversBottom, isBelowKind, ROWS, rowOfType, type BuildPiece, type Row } from './pieces';

export type Held = Partial<Record<Row, string>>;

export interface Board {
  studio: StudioEditorState;
  /** Which piece of the outfit each row shows; the others are listed below the rows. */
  held: Held;
  pins: Row[];
  /** Rows that still take the first piece that loads. */
  unfilled: Row[];
  /** The bottom a one-piece pushed out, to come back when it leaves. */
  stash: BuildPiece | null;
  /** Whether the stashed bottom is still to come back. */
  owed?: boolean;
  /** Set by the person's own changes; only those are worth keeping as a draft. */
  touched: boolean;
}

export const EMPTY_BOARD: Board = {
  studio: INITIAL_STUDIO_STATE,
  held: {},
  pins: [],
  unfilled: [...ROWS],
  stash: null,
  touched: false,
};

export type BoardAction =
  | { type: 'LOAD'; items: BuildPiece[]; name: string; occasion: string | null; held?: Held; pins?: Row[] }
  | { type: 'SWIPE'; row: Row; piece: BuildPiece | null }
  | { type: 'FILL'; row: Row; piece: BuildPiece }
  | { type: 'PIN'; row: Row }
  | { type: 'PICK'; piece: BuildPiece }
  /** `wait` keeps a pushed-out bottom away until RETURN. */
  | { type: 'REMOVE'; id: string; wait?: boolean }
  | { type: 'RETURN' }
  /** A typed match: unlike PICK it never takes a piece off, and it replaces its own kind. */
  | { type: 'ADD'; piece: BuildPiece }
  /** Puts a piece where another one was, in its row or below the rows. */
  | { type: 'SWAP'; out: string; piece: BuildPiece }
  /** Adds what a rule of the piece `askedBy` wants, in place of what is worn there. */
  | { type: 'WEAR'; piece: BuildPiece; askedBy: string }
  | { type: 'UNDO'; before: Board }
  /** Leaves empty rows empty from here on. */
  | { type: 'SETTLE' }
  /** `from` is the outfit the merge was asked for. */
  | { type: 'MERGE'; items: BuildPiece[]; from?: readonly BuildPiece[] }
  | { type: 'NAME'; name: string }
  | { type: 'OCCASION'; occasion: string }
  | { type: 'RESET' };

export function rowPiece(board: Board, row: Row): BuildPiece | null {
  return board.studio.items.find((item) => item.id === board.held[row]) ?? null;
}

export function isBottomCovered(board: Board): boolean {
  return board.studio.items.some(coversBottom);
}

export function visibleRows(board: Board): Row[] {
  return ROWS.filter((row) => row !== 'bottom' || !!board.held.bottom || !isBottomCovered(board));
}

/** The pieces no row holds. */
export function extrasOf(board: Board): BuildPiece[] {
  const held = new Set(Object.values(board.held));
  return board.studio.items.filter((item) => !held.has(item.id));
}

/** Gives each row without a piece the first one of its kind that no row shows yet. */
function adopt(items: BuildPiece[], held: Held, pins: Row[]): Held {
  const next: Held = {};
  for (const row of ROWS) {
    if (pins.includes(row) && !held[row]) continue;
    const kept = items.find((item) => item.id === held[row]);
    const piece = kept ?? items.find((item) => rowOfType(item.type) === row);
    if (piece) next[row] = piece.id;
  }
  return next;
}

function withItems(board: Board, items: BuildPiece[], held: Held): Board {
  return { ...board, held, studio: studioReducer(board.studio, { type: 'REPLACE_CANVAS', items }) };
}

function place(board: Board, row: Row, piece: BuildPiece | null, wait = false): Board {
  const wasCovered = isBottomCovered(board);
  const held = { ...board.held };
  let items: BuildPiece[] = board.studio.items.filter(
    (item) => item.id !== held[row] && item.id !== piece?.id
  );
  for (const other of ROWS) if (held[other] === piece?.id) delete held[other];
  delete held[row];
  if (piece) {
    items = [...items, piece];
    held[row] = piece.id;
  }
  if (!wasCovered && items.some(coversBottom)) {
    const stash = items.find((item) => item.id === held.bottom) ?? null;
    items = items.filter((item) => item.id !== held.bottom);
    delete held.bottom;
    return { ...withItems(board, items, held), stash };
  }
  return withBottomBack(board, items, held, wait);
}

/** Puts the pushed-out bottom back once the last one-piece has left. */
function withBottomBack(board: Board, items: BuildPiece[], held: Held, wait = false): Board {
  const { stash } = board;
  const uncovered = isBottomCovered(board) && !items.some(coversBottom);
  if (!uncovered || !stash || held.bottom || items.some((item) => item.id === stash.id)) {
    return withItems(board, items, held);
  }
  if (wait) return { ...withItems(board, items, held), owed: true };
  return { ...withItems(board, [...items, stash], { ...held, bottom: stash.id }), stash: null };
}

/** The pushed-out bottom that was kept away and may still come back. */
export function owedBottom(board: Board): BuildPiece | null {
  const { owed, stash, held, studio } = board;
  const taken = !!held.bottom || studio.items.some((item) => item.id === stash?.id || coversBottom(item));
  return owed && !taken ? stash : null;
}

/** A pinned bottom cannot be pushed out by a one-piece. */
export function blockedByPin(board: Board, piece: BuildPiece): boolean {
  return board.pins.includes('bottom') && coversBottom(piece);
}

/** The pinned piece a new one of its kind would have to replace. */
export function pinnedTwin(board: Board, piece: BuildPiece): BuildPiece | null {
  const row = rowOfType(piece.type);
  const shown = row && board.pins.includes(row) ? rowPiece(board, row) : null;
  return shown && shown.id !== piece.id && ITEM_ROLE[shown.type] === ITEM_ROLE[piece.type] ? shown : null;
}

/** A second piece of this kind outside its row, or a second belt, socks or watch band. */
function looseTwin(board: Board, piece: BuildPiece): BuildPiece | undefined {
  const row = rowOfType(piece.type);
  const below = ADD_BELOW.find((kind) => isBelowKind(piece, kind));
  if (!row && !below) return undefined;
  return extrasOf(board).find((item) => row
    ? rowOfType(item.type) === row && ITEM_ROLE[item.type] === ITEM_ROLE[piece.type]
    : isBelowKind(item, below!));
}

/** Whether a piece without a row takes the place of another, such as one tie of another. */
function standsIn(piece: BuildPiece, worn: BuildPiece): boolean {
  // A bra is worn with panties, and "accessories" holds unlike things.
  if (rowOfType(piece.type) || ['underwear', 'accessories'].includes(piece.type)) return false;
  return placeOf(piece.type) === placeOf(worn.type);
}

/** The row whose pin keeps this piece in the outfit. */
export function pinOf(board: Board, id: string): Row | undefined {
  return board.pins.find((row) => board.held[row] === id);
}

export function boardReducer(board: Board, action: BoardAction): Board {
  switch (action.type) {
    case 'LOAD': {
      const studio = studioReducer(board.studio, {
        type: 'LOAD',
        state: { items: action.items, name: action.name, occasion: action.occasion },
      });
      const held = adopt(action.items, action.held ?? {}, action.pins ?? []);
      return { ...EMPTY_BOARD, studio, held, pins: action.pins ?? [], unfilled: [] };
    }
    case 'SWIPE': {
      if (board.pins.includes(action.row)) return board;
      if (action.piece && blockedByPin(board, action.piece)) return board;
      if ((action.piece?.id ?? undefined) === board.held[action.row]) return board;
      const unfilled = board.unfilled.filter((row) => row !== action.row);
      return { ...place(board, action.row, action.piece), unfilled, touched: true };
    }
    case 'FILL': {
      const open = board.unfilled.includes(action.row) && !board.held[action.row];
      if (!open || (action.row === 'bottom' && isBottomCovered(board))) return board;
      if (blockedByPin(board, action.piece) || board.studio.items.some((item) => item.id === action.piece.id)) return board;
      return { ...place(board, action.row, action.piece), unfilled: board.unfilled.filter((row) => row !== action.row) };
    }
    case 'PIN': {
      const pins = board.pins.includes(action.row)
        ? board.pins.filter((row) => row !== action.row)
        : [...board.pins, action.row];
      return { ...board, pins, unfilled: board.unfilled.filter((row) => row !== action.row), touched: true };
    }
    case 'PICK': {
      if (board.studio.items.some((item) => item.id === action.piece.id)) {
        return boardReducer(board, { type: 'REMOVE', id: action.piece.id });
      }
      if (blockedByPin(board, action.piece)) return board;
      const row = rowOfType(action.piece.type);
      const shown = row ? rowPiece(board, row) : null;
      // Another piece of the same kind is a swap; a different kind is worn with it.
      const onePiece = coversBottom(action.piece);
      const swaps = row && !board.pins.includes(row)
        && (!shown || (row === 'top' && onePiece) || ITEM_ROLE[shown.type] === ITEM_ROLE[action.piece.type]);
      let next: Board;
      if (swaps) {
        next = place(board, row, action.piece);
      } else {
        // A one-piece worn beside what the row shows still takes the bottom's place.
        const bottom = onePiece && !isBottomCovered(board) ? rowPiece(board, 'bottom') : null;
        const held = { ...board.held };
        if (bottom) delete held.bottom;
        const rest = board.studio.items.filter((item) => item.id !== bottom?.id);
        next = { ...withItems(board, [...rest, action.piece], held), stash: bottom ?? board.stash };
      }
      return { ...next, unfilled: next.unfilled.filter((other) => other !== row), touched: true };
    }
    case 'REMOVE': {
      const row = ROWS.find((candidate) => board.held[candidate] === action.id);
      if (row) {
        if (board.pins.includes(row)) {
          return boardReducer({ ...board, pins: board.pins.filter((pinned) => pinned !== row) }, action);
        }
        return { ...place(board, row, null, action.wait), unfilled: board.unfilled.filter((other) => other !== row), touched: true };
      }
      const items = board.studio.items.filter((item) => item.id !== action.id);
      return { ...withBottomBack(board, items, board.held, action.wait), touched: true };
    }
    case 'RETURN': {
      if (!board.owed) return board;
      const bottom = owedBottom(board);
      const settled = { ...board, owed: false };
      if (!bottom) return settled;
      return { ...withItems(settled, [...board.studio.items, bottom], { ...board.held, bottom: bottom.id }), stash: null };
    }
    case 'ADD': {
      if (board.studio.items.some((item) => item.id === action.piece.id) || pinnedTwin(board, action.piece)) return board;
      if (blockedByPin(board, action.piece)) return board;
      const twin = looseTwin(board, action.piece);
      const cleared = twin ? boardReducer(board, { type: 'REMOVE', id: twin.id }) : board;
      return boardReducer(cleared, { type: 'PICK', piece: action.piece });
    }
    case 'SWAP': {
      const { items } = board.studio;
      if (!items.some((item) => item.id === action.out) || items.some((item) => item.id === action.piece.id)) return board;
      const row = ROWS.find((candidate) => board.held[candidate] === action.out);
      if (row) return pinOf(board, action.out) ? board : { ...place(board, row, action.piece), touched: true };
      return { ...withItems(board, items.map((item) => (item.id === action.out ? action.piece : item)), board.held), touched: true };
    }
    case 'WEAR': {
      const { items } = board.studio;
      const asking = items.find((item) => item.id === action.askedBy);
      const worn = items.find((item) => item !== asking && standsIn(action.piece, item));
      const next = boardReducer(board, worn
        ? { type: 'SWAP', out: worn.id, piece: action.piece }
        : { type: 'ADD', piece: action.piece });
      if (!asking || next.studio.items.includes(asking)) return next;
      // The piece that asks is worn with the new one, never replaced by it.
      const stash = next.stash === asking ? null : next.stash;
      return { ...withItems(next, [...next.studio.items, asking], next.held), stash };
    }
    case 'UNDO':
      return {
        ...board,
        held: action.before.held,
        stash: action.before.stash,
        studio: { ...board.studio, items: action.before.studio.items },
        touched: true,
      };
    case 'SETTLE':
      return { ...board, unfilled: [] };
    case 'MERGE':
      if (action.from && action.from !== board.studio.items) return board;
      // A new list would turn away a second answer asked for this same outfit.
      if (action.items.length === board.studio.items.length
        && action.items.every((item) => board.studio.items.some((kept) => kept.id === item.id))) {
        return { ...board, unfilled: [] };
      }
      return { ...withItems(board, action.items, adopt(action.items, board.held, board.pins)), unfilled: [], touched: true };
    case 'NAME':
      return { ...board, studio: studioReducer(board.studio, { type: 'SET_NAME', name: action.name }), touched: true };
    case 'OCCASION':
      return { ...board, studio: studioReducer(board.studio, { type: 'SET_OCCASION', occasion: action.occasion }), touched: true };
    case 'RESET':
      return EMPTY_BOARD;
  }
}
