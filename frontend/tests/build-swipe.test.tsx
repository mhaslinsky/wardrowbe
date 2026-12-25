import { LightboxProvider } from '@/lib/lightbox-context';
import { sessionMock } from './setup';
import { readFileSync } from 'node:fs';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import StudioEditorPage from '@/app/dashboard/outfits/new/page';
import { boardReducer, EMPTY_BOARD, extrasOf, visibleRows, type Board, type BoardAction } from '@/components/look/build/board';
import { ROWS, rowOfType, type BuildPiece, type Row } from '@/components/look/build/pieces';
import { ApiError } from '@/lib/api';
import { createQueryClient } from '@/lib/query-client';
import { queryKeys } from '@/lib/hooks/query-keys';

const state = vi.hoisted(() => ({
  create: vi.fn(),
  /** The bodies sent for a name, and what answers them. */
  named: [] as string[][],
  naming: (() => Promise.resolve({ name: null })) as () => Promise<{ name: string | null }>,
  toast: vi.fn(),
  saving: false,
  answered: [] as string[],
  edit: null as string | null,
  /** The outfit a new one starts from. */
  from: null as string | null,
  patch: vi.fn(),
  outfitRecord: null as unknown,
  /** The day in the address, and where the page went. */
  day: null as string | null,
  went: vi.fn(),
  /** The answer to a plan, and what the person was told. */
  plan: vi.fn(),
  told: vi.fn(),
  outfit: undefined as unknown,
  asked: [] as string[],
  wait: {} as Record<string, Promise<void>>,
  broken: [] as string[],
  tried: 0,
  /** How the next reads of a piece answer, before they answer as usual. */
  reads: {} as Record<string, ('gone' | 'broken')[]>,
  /** The pieces of the one try record, and whether its picture is older than they are. */
  record: null as { items: string[]; stale: boolean } | null,
  /** What Let AI finish this answers. */
  suggested: [] as { id: string; type: string; name: string }[],
  wardrobe: {} as Record<string, { id: string; type: string; name: string; needs_wash?: boolean; is_archived?: boolean }[]>,
  single: {} as Record<string, { id: string; type: string; name: string }>,
}));

vi.mock('sonner', () => ({ toast: { error: state.toast, success: state.told, info: vi.fn() } }));
vi.mock('next/image', () => ({ default: ({ fill, ...props }: any) => <img {...props} /> }));
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: (to: string) => state.went('push', to), replace: (to: string) => state.went('replace', to), back: () => state.went('back') }),
  useSearchParams: () => new URLSearchParams(state.edit ? `edit=${state.edit}` : state.from ? `from=${state.from}` : state.day ? `day=${state.day}` : ''),
}));
vi.mock('@/lib/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/lib/api')>(),
  api: {
    post: async (url: string, body?: { items: string[] }) => {
      if (url === '/suggestions/plan') return state.plan(body);
      if (url === '/outfits/suggest-name') {
        state.named.push(body!.items);
        return state.naming();
      }
      if (url === '/outfits/try') {
        state.tried += 1;
        // The record takes the new pieces, and the picture it has was drawn for the earlier ones.
        const changed = !!state.record && [...state.record.items].sort().join() !== [...body!.items].sort().join();
        state.record = { items: body!.items, stale: !!state.record?.stale || changed };
        const items = body!.items.map((id) => Object.values(state.wardrobe).flat().find((item) => item.id === id));
        return { outfit: { id: 'tried', items }, only_try: true, saved: false, small_pieces_differ: false };
      }
      if (url.includes('/preview')) {
        if (state.record) state.record.stale = false;
        return { image_url: '/redrawn.jpg', medium_url: '/redrawn.jpg', created_at: '2', stale: false, comment: '' };
      }
      await state.wait.assist;
      state.answered.push('assist');
      return { items: state.suggested };
    },
    get: async (url: string, options?: { params: Record<string, string> }) => {
      if (url.startsWith('/outfits/')) return { image_url: '/tried.jpg', medium_url: '/tried.jpg', created_at: '1', stale: !!state.record?.stale, stale_reasons: ['clothes'], comment: '' };
      if (url !== '/items') {
        const id = url.split('/').pop()!;
        await state.wait[id];
        state.answered.push(id);
        const scripted = state.reads[id]?.shift();
        if (scripted) throw new ApiError(scripted, scripted === 'gone' ? 404 : 500, {});
        if (state.broken.includes(id)) throw new ApiError('broken', 500, {});
        const found = state.single[id] ?? Object.values(state.wardrobe).flat().find((item) => item.id === id);
        if (!found) throw new ApiError('gone', 404, {});
        return found;
      }
      state.asked.push(`${options!.params.group}:${options!.params.page}`);
      await new Promise((resolve) => setTimeout(resolve));
      await state.wait[options!.params.group];
      const items = state.wardrobe[options!.params.group] ?? [];
      state.answered.push(`${options!.params.group}:${options!.params.page}`);
      const page = Number(options!.params.page), size = Number(options!.params.page_size);
      return { items: items.slice((page - 1) * size, page * size), page, has_more: page * size < items.length, total: items.length, page_size: size };
    },
  },
}));
vi.mock('@/lib/hooks/use-outfits', () => ({
  useOutfit: () => ({ data: state.edit || state.from ? state.outfit : undefined, isLoading: false, isError: false, error: null, refetch: vi.fn() }),
}));
vi.mock('@/lib/hooks/use-studio', () => ({
  useCreateStudioOutfit: () => ({ mutateAsync: state.create, isPending: state.saving }),
  usePatchOutfit: () => ({ mutateAsync: state.patch, isPending: false }),
}));
vi.mock('@/lib/hooks/use-outfit-record', () => ({
  useOutfitRecord: (id?: string) => ({ data: id ? state.outfitRecord : undefined }),
}));
vi.mock('@/lib/hooks/use-user', () => ({ useUserToday: () => () => '2026-12-23' }));
vi.mock('@/lib/hooks/use-translated-constants', () => ({
  useTypeLabel: () => (value: string) => value,
  useSubtypeLabel: () => (value: string) => value,
  useColorLabel: () => (value: string) => value,
}));
vi.mock('@/components/shared/occasion-chips', () => ({
  OccasionChips: ({ onSelect }: { onSelect: (value: string) => void }) => (
    <button type="button" onClick={() => onSelect('casual')}>casual</button>
  ),
}));
vi.mock('@/components/shared/item-picker', () => ({ ItemPicker: () => null }));
vi.mock('@/components/shared/clone-to-lookbook-dialog', () => ({ CloneToLookbookDialog: () => null }));

const SLIDE = 236;
const scrolled = new WeakMap<Element, number>();

beforeEach(() => {
  // The test DOM has no layout, so slides get a width and lists keep their scroll position.
  vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(SLIDE);
  Object.defineProperty(Element.prototype, 'scrollLeft', {
    configurable: true,
    get() { return scrolled.get(this) ?? 0; },
    set(value: number) { scrolled.set(this, value); },
  });
  window.localStorage.clear();
  Object.assign(sessionMock, { status: 'authenticated', data: { user: { id: 'me' }, expires: '' } });
  state.create.mockReset().mockResolvedValue({ id: 'saved' });
  state.single = {};
  state.edit = null;
  state.from = null;
  state.outfitRecord = null;
  state.patch.mockReset().mockResolvedValue({ id: 'saved' });
  state.day = null;
  state.went.mockReset();
  state.plan.mockReset().mockResolvedValue({ id: 's-saved' });
  state.told.mockReset();
  state.outfit = undefined;
  state.asked = [];
  state.answered = [];
  state.saving = false;
  state.named = [];
  state.naming = () => Promise.resolve({ name: null });
  state.toast.mockReset();
  state.wait = {};
  state.broken = [];
  state.tried = 0;
  state.reads = {};
  state.record = null;
  state.suggested = [{ id: 'ai-belt', type: 'belt', name: 'Suggested belt' }];
  state.wardrobe = {
    layers: [{ id: 'jacket', type: 'jacket', name: 'Jacket' }],
    tops: [
      { id: 'tee', type: 't-shirt', name: 'Tee' },
      { id: 'polo', type: 'polo', name: 'Polo', needs_wash: true },
      { id: 'dress', type: 'dress', name: 'Dress' },
    ],
    bottoms: [{ id: 'jeans', type: 'jeans', name: 'Jeans' }],
    shoes: [{ id: 'boots', type: 'boots', name: 'Boots' }],
  };
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  delete (Element.prototype as { scrollLeft?: number }).scrollLeft;
});

function open() {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <StudioEditorPage />
    </QueryClientProvider>
  );
}

const lane = (row: Row) => document.querySelector(`[data-row="${row}"]`) as HTMLElement;
const shown = (row: Row) => lane(row)?.querySelector('[aria-current="true"]')?.textContent
  || lane(row)?.querySelector('[aria-current="true"] img')?.getAttribute('alt')
  || null;

/** Brings the slide holding this piece, or the empty one, to the middle as a finger would. */
function swipeTo(row: Row, name: string) {
  const list = lane(row).querySelector('ul')!;
  const position = Array.from(list.children).findIndex((slide) => slide.textContent?.startsWith(name));
  expect(position).toBeGreaterThanOrEqual(0);
  act(() => {
    list.scrollLeft = position * SLIDE;
    fireEvent.scroll(list);
  });
}

async function save() {
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  const sheet = await screen.findByRole('dialog');
  fireEvent.change(within(sheet).getByLabelText(/^name/), { target: { value: 'Friday' } });
  fireEvent.click(within(sheet).getByRole('button', { name: 'casual' }));
  fireEvent.click(within(sheet).getByRole('button', { name: 'save' }));
  await waitFor(() => expect(state.create).toHaveBeenCalled());
  return state.create.mock.calls[0][0];
}

async function ready() {
  await waitFor(() => expect(shown('shoes')).toBe('Boots'));
  await waitFor(() => expect(shown('top')).toBe('Tee'));
}

it('starts with the first piece of each row and saves the one swiped to', async () => {
  open();
  await ready();
  swipeTo('top', 'Polo');
  expect(within(lane('top')).getByText('needsWash')).toBeInTheDocument();
  expect((await save()).items.sort()).toEqual(['boots', 'jacket', 'jeans', 'polo']);
});

it('loads the next page near the end of a row, and saves a piece from it', async () => {
  state.wardrobe.tops = Array.from({ length: 25 }, (_, position) => (
    { id: `tee-${position}`, type: 't-shirt', name: `Tee ${position}.` }
  ));
  open();
  await waitFor(() => expect(shown('top')).toBe('Tee 0.'));
  await waitFor(() => expect(shown('shoes')).toBe('Boots'));
  expect(within(lane('top')).queryByText('Tee 20.')).toBeNull();
  const list = lane('top').querySelector('ul')!;
  act(() => {
    list.scrollLeft = 19 * SLIDE;
    fireEvent.scroll(list);
  });
  await within(lane('top')).findByText('Tee 24.');
  act(() => {
    list.scrollLeft = 25 * SLIDE;
    fireEvent.scroll(list);
  });
  expect((await save()).items).toContain('tee-24');
});

it('keeps a pinned row where it is', async () => {
  open();
  await ready();
  fireEvent.click(within(lane('top')).getByRole('button', { name: 'pin' }));
  swipeTo('top', 'Polo');
  expect(within(lane('top')).getByRole('button', { name: 'next' })).toBeDisabled();
  expect((await save()).items).toContain('tee');
});

it('lets a one-piece take the place of top and bottom, and gives the bottom back', async () => {
  open();
  await ready();
  swipeTo('top', 'Dress');
  expect(lane('bottom')).toBeNull();
  expect(JSON.parse(window.localStorage.getItem('studio_draft_v2:me')!).items).not.toContain('jeans');
  swipeTo('top', 'Tee');
  await waitFor(() => expect(shown('bottom')).toBe('Jeans'));
});

it('keeps one-pieces out of the top row while the bottom is pinned', async () => {
  open();
  await ready();
  fireEvent.click(within(lane('bottom')).getByRole('button', { name: 'pin' }));
  expect(within(lane('top')).queryByText('Dress')).toBeNull();
});

it('saves with an empty row', async () => {
  state.wardrobe.shoes = [];
  open();
  await waitFor(() => expect(shown('top')).toBe('Tee'));
  await waitFor(() => expect(shown('layer')).toBe('Jacket'));
  swipeTo('layer', 'empty.layer');
  expect((await save()).items.sort()).toEqual(['jeans', 'tee']);
});

it('brings a draft back with pieces the rows have not loaded, its empty rows and its pins', async () => {
  state.single = { old: { id: 'old', type: 'shirt', name: 'Shirt from page five' } };
  window.localStorage.setItem('studio_draft_v2:me', JSON.stringify({
    items: ['old'], name: '', occasion: null, held: { top: 'old' }, pins: ['top'], timestamp: Date.now(),
  }));
  open();
  await waitFor(() => expect(shown('top')).toBe('Shirt from page five'));
  await waitFor(() => expect(lane('shoes').textContent).toContain('Boots'));
  expect(shown('shoes')).toBe('empty.shoes');
  expect(within(lane('top')).getByRole('button', { name: 'unpin' })).toBeInTheDocument();
  expect((await save()).items).toEqual(['old']);
});

it('keeps the outfit after the page is left', async () => {
  open();
  await ready();
  swipeTo('top', 'Polo');
  cleanup();
  state.single = Object.fromEntries(
    Object.values(state.wardrobe).flat().map((item) => [item.id, item])
  );
  open();
  await waitFor(() => expect(shown('top')).toContain('Polo'));
});

/** An answer the test lets through when it likes. */
function heldName() {
  let answer!: (name: string | null) => void;
  const held = new Promise<{ name: string | null }>((resolve) => { answer = (name) => resolve({ name }); });
  state.naming = () => held;
  return (name: string | null) => act(async () => {
    answer(name);
    await held;
    // The query tells the screen on the next turn of the event loop.
    await new Promise((resolve) => setTimeout(resolve));
  });
}

async function openSheet() {
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  const sheet = await screen.findByRole('dialog');
  return { sheet, box: within(sheet).getByLabelText('name') as HTMLInputElement };
}

function saveFrom(sheet: HTMLElement) {
  fireEvent.click(within(sheet).getByRole('button', { name: 'casual' }));
  fireEvent.click(within(sheet).getByRole('button', { name: 'save' }));
}

const saved = async () => {
  await waitFor(() => expect(state.create).toHaveBeenCalled());
  return state.create.mock.calls[0][0];
};

const closeSheet = () => fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });

it('fills the name box, and asks about the same pieces once', async () => {
  state.naming = () => Promise.resolve({ name: 'Rust city layers' });
  open();
  await ready();
  let { sheet, box } = await openSheet();
  await waitFor(() => expect(box).toHaveValue('Rust city layers'));
  closeSheet();
  ({ sheet, box } = await openSheet());
  expect(box).toHaveValue('Rust city layers');
  expect(state.named).toEqual([['boots', 'jacket', 'jeans', 'tee']]);
  saveFrom(sheet);
  expect(await saved()).toMatchObject({ name: 'Rust city layers', name_is_suggestion: true });
});

it('asks again for other pieces at the next opening', async () => {
  state.naming = () => Promise.resolve({ name: 'First look' });
  open();
  await ready();
  const { box } = await openSheet();
  await waitFor(() => expect(box).toHaveValue('First look'));
  closeSheet();
  state.naming = () => Promise.resolve({ name: 'Second look' });
  swipeTo('top', 'Polo');
  const again = await openSheet();
  await waitFor(() => expect(again.box).toHaveValue('Second look'));
  expect(state.named).toHaveLength(2);
});

it('asks for the new pieces when AI adds one behind the open sheet', async () => {
  state.single = { 'ai-belt': { id: 'ai-belt', type: 'belt', name: 'Suggested belt' } };
  state.naming = () => Promise.resolve({ name: 'First look' });
  open();
  await ready();
  const { sheet, box } = await openSheet();
  await waitFor(() => expect(box).toHaveValue('First look'));
  const answer = heldName();
  fireEvent.click(within(sheet).getByRole('button', { name: 'casual' }));
  fireEvent.click(within(sheet).getByRole('button', { name: 'letAiFinish' }));
  await waitFor(() => expect(state.named).toHaveLength(2));
  expect(state.named[1]).toContain('ai-belt');
  expect(box).toHaveValue('');
  await answer('Belted look');
  expect(box).toHaveValue('Belted look');
});

it('shows the plain name for more pieces than can be asked about', async () => {
  const many = Array.from({ length: 21 }, (_, position) => (
    { id: `piece-${position}`, type: 'belt', name: `Belt ${position}` }
  ));
  state.single = Object.fromEntries(many.map((item) => [item.id, item]));
  draftOf(many.map((item) => item.id));
  open();
  await waitFor(() => expect(screen.getByRole('button', { name: 'save' })).toBeEnabled());
  const { box } = await openSheet();
  expect(box).toHaveValue('Belt');
  expect(state.named).toEqual([]);
});

it.each([['Mine'], ['']])('keeps %j typed before a late answer', async (typed) => {
  const answer = heldName();
  open();
  await ready();
  const { box } = await openSheet();
  expect(box).toHaveAttribute('placeholder', 'naming');
  fireEvent.change(box, { target: { value: 'M' } });
  fireEvent.change(box, { target: { value: typed } });
  await answer('Too late');
  expect(box).toHaveValue(typed);
});

it('stays empty once a filled name is cleared, and saves the plain one', async () => {
  state.naming = () => Promise.resolve({ name: 'Rust city layers' });
  open();
  await ready();
  const { sheet, box } = await openSheet();
  await waitFor(() => expect(box).toHaveValue('Rust city layers'));
  fireEvent.change(box, { target: { value: '' } });
  expect(box).toHaveValue('');
  saveFrom(sheet);
  expect(await saved()).toMatchObject({ name: 'Jeans', name_is_suggestion: true });
});

it.each([
  ['the server has no AI name', () => Promise.resolve({ name: null })],
  ['the request fails', () => Promise.reject(new ApiError('down', 500, {}))],
])('fills the plain name when %s', async (_case, naming) => {
  state.naming = naming;
  open();
  await ready();
  const { box } = await openSheet();
  await waitFor(() => expect(box).toHaveValue('Jeans'));
});

it('sends a typed name as the person\'s own, also for a worn outfit', async () => {
  open();
  await ready();
  const { sheet, box } = await openSheet();
  fireEvent.change(box, { target: { value: 'Mine' } });
  fireEvent.click(within(sheet).getByRole('checkbox'));
  saveFrom(sheet);
  expect(await saved()).toMatchObject({ name: 'Mine', name_is_suggestion: false, mark_worn: true });
});

it('saves at once with the plain name while no name has come', async () => {
  heldName();
  open();
  await ready();
  const { sheet, box } = await openSheet();
  expect(box).toHaveValue('');
  saveFrom(sheet);
  expect(await saved()).toMatchObject({ name: 'Jeans', name_is_suggestion: true });
});

it.each([
  ['an outfit being edited', () => {
    state.edit = 'saved';
    state.single = { kept: { id: 'kept', type: 'shirt', name: 'Kept shirt' } };
    state.outfit = { id: 'saved', name: 'Old name', occasion: 'casual', items: [state.single.kept] };
  }],
  ['a draft with a name', () => {
    state.single = { kept: { id: 'kept', type: 'shirt', name: 'Kept shirt' } };
    draftOf(['kept'], { name: 'Old name' });
  }],
])('keeps the name of %s', async (_case, arrange) => {
  arrange();
  open();
  await waitFor(() => expect(screen.getByRole('button', { name: 'save' })).toBeEnabled());
  const { box } = await openSheet();
  expect(box).toHaveValue('Old name');
  expect(state.named).toEqual([]);
});

function gate(key: string) {
  let release = () => {};
  state.wait[key] = new Promise<void>((resolve) => { release = resolve; });
  return () => act(async () => release());
}
const stored = () => JSON.parse(window.localStorage.getItem('studio_draft_v2:me')!);
const draftOf = (items: string[], rest: object = {}) => window.localStorage.setItem(
  'studio_draft_v2:me', JSON.stringify({ items, name: '', occasion: null, timestamp: Date.now(), ...rest })
);
const piece = (id: string, type: string): BuildPiece => ({ id, type, name: id });
const CLOSET = [
  piece('tee', 't-shirt'), piece('dress', 'dress'), piece('jeans', 'jeans'), piece('tights', 'tights'),
  piece('coat', 'coat'), piece('suit', 'suit'), piece('boots', 'boots'), piece('belt', 'belt'),
];
const [tee, dress, jeans, tights, coat] = CLOSET;

const shownIds = (board: Board) => [
  ...visibleRows(board).map((row) => board.held[row]).filter(Boolean),
  ...extrasOf(board).map((item) => item.id),
].sort();
const savedIds = (board: Board) => board.studio.items.map((item) => item.id).sort();
const run = (...actions: BoardAction[]) => actions.reduce(boardReducer, EMPTY_BOARD);
const load = (...items: BuildPiece[]): BoardAction => ({ type: 'LOAD', items, name: '', occasion: null });

describe('what is saved is what is on screen', () => {
  it.each([
    ['chosen from the list', run({ type: 'PICK', piece: dress }, { type: 'PICK', piece: tights })],
    ['already in a saved outfit', run(load(dress, tights))],
    ['added by a merge', run({ type: 'PICK', piece: dress }, { type: 'MERGE', items: [dress, tights] })],
  ])('shows the row of a bottom under a one-piece %s', (_, board) => {
    expect(visibleRows(board)).toContain('bottom');
    expect(board.held.bottom).toBe('tights');
  });

  it.each([
    ['over another top', run({ type: 'PICK', piece: jeans }, { type: 'PICK', piece: tee }, { type: 'PICK', piece: dress })],
    ['with the top pinned', run({ type: 'PICK', piece: jeans }, { type: 'PICK', piece: tee }, { type: 'PIN', row: 'top' }, { type: 'PICK', piece: dress })],
    ['a suit over a coat', run({ type: 'PICK', piece: jeans }, { type: 'PICK', piece: coat }, { type: 'PICK', piece: CLOSET[5] })],
  ])('empties the bottom row when a one-piece is chosen %s', (_, board) => {
    expect(savedIds(board)).not.toContain('jeans');
  });

  it('holds in every state a few actions can reach', () => {
    const actions: BoardAction[] = [
      load(dress, tights), load(tee, jeans, CLOSET[7]), { type: 'MERGE', items: [dress, tights, coat] },
      ...CLOSET.map((item): BoardAction => ({ type: 'PICK', piece: item })),
      ...CLOSET.map((item): BoardAction => ({ type: 'REMOVE', id: item.id })),
      ...ROWS.map((row): BoardAction => ({ type: 'PIN', row })),
      ...ROWS.flatMap((row) => [null, ...CLOSET.filter((item) => rowOfType(item.type) === row)]
        .map((item): BoardAction => ({ type: 'SWIPE', row, piece: item }))),
    ];
    let states = [EMPTY_BOARD];
    const seen = new Set<string>();
    const wrong: string[] = [];
    for (let depth = 0; depth < 4; depth++) {
      states = states.flatMap((board) => actions.map((action) => boardReducer(board, action))).filter((board) => {
        const key = JSON.stringify([board.held, board.pins, board.stash?.id, savedIds(board)]);
        if (seen.has(key)) return false;
        seen.add(key);
        if (String(shownIds(board)) !== String(savedIds(board))) wrong.push(key);
        return true;
      });
    }
    expect(wrong.slice(0, 3)).toEqual([]);
  });
});

it('does not bring a draft into an outfit opened while the draft loads', async () => {
  state.single = { old: { id: 'old', type: 'shirt', name: 'Old shirt' } };
  const release = gate('old');
  draftOf(['old']);
  const client = new QueryClient();
  const tree = () => <QueryClientProvider client={client}><StudioEditorPage /></QueryClientProvider>;
  const view = render(tree());
  state.single.kept = { id: 'kept', type: 'shirt', name: 'Kept shirt' };
  state.edit = 'saved';
  state.outfit = { id: 'saved', name: 'Saved', occasion: 'casual', items: [{ id: 'kept', type: 'shirt', name: 'Kept shirt' }] };
  view.rerender(tree());
  await waitFor(() => expect(shown('top')).toBe('Kept shirt'));
  await release();
  await waitFor(() => expect(client.getQueryData(queryKeys.item('old'))).toBeDefined());
  await act(async () => {});
  expect(shown('top')).toBe('Kept shirt');
});

it('keeps row pages under the item list key, so item changes refresh them', async () => {
  const client = new QueryClient();
  render(<QueryClientProvider client={client}><StudioEditorPage /></QueryClientProvider>);
  await ready();
  state.wardrobe.shoes = [{ id: 'loafers', type: 'shoes', name: 'Loafers' }, ...state.wardrobe.shoes];
  await act(() => client.invalidateQueries({ queryKey: queryKeys.items.all }));
  await waitFor(() => expect(lane('shoes').textContent).toContain('Loafers'));
});

it('starts a new outfit from another one and leaves the stored draft alone', async () => {
  draftOf(['jeans'], { name: 'My draft' });
  const before = window.localStorage.getItem('studio_draft_v2:me');
  state.from = 'worn';
  state.wardrobe.shoes.push({ id: 'runners', type: 'sneakers', name: 'Runners' });
  state.outfit = { id: 'worn', name: 'Christmas look', occasion: 'casual', items: [state.wardrobe.tops[0], state.wardrobe.bottoms[0], state.wardrobe.shoes[0]] };
  open();
  await waitFor(() => expect(shown('shoes')).toBe('Boots'));
  expect(shown('top')).toBe('Tee');
  await waitFor(() => expect(lane('shoes').textContent).toContain('Runners'));
  swipeTo('shoes', 'Runners');
  await waitFor(() => expect(shown('shoes')).toBe('Runners'));
  const { sheet, box } = await openSheet();
  expect(box).not.toHaveValue('Christmas look');
  fireEvent.change(box, { target: { value: 'With runners' } });
  saveFrom(sheet);
  const sent = await saved();
  expect(sent).toMatchObject({ name: 'With runners', occasion: 'casual', starts_from: 'worn' });
  expect([...sent.items].sort()).toEqual(['jeans', 'runners', 'tee']);
  expect(state.patch).not.toHaveBeenCalled();
  expect(window.localStorage.getItem('studio_draft_v2:me')).toBe(before);
});

it('says why a new outfit with the same main pieces is not saved, and keeps the draft on Start fresh', async () => {
  draftOf(['jeans']);
  const before = window.localStorage.getItem('studio_draft_v2:me');
  state.from = 'worn';
  state.outfit = { id: 'worn', name: 'Look', occasion: 'casual', items: [state.wardrobe.tops[0], state.wardrobe.shoes[0]] };
  state.create.mockRejectedValueOnce(new ApiError('Refused', 409, { detail: { error_code: 'SAME_OUTFIT' } }));
  open();
  await waitFor(() => expect(shown('shoes')).toBe('Boots'));
  const { sheet } = await openSheet();
  saveFrom(sheet);
  await waitFor(() => expect(state.toast).toHaveBeenCalledWith('sameMain'));
  expect(state.went).not.toHaveBeenCalled();
  fireEvent.click(within(sheet).getByRole('button', { name: 'draft.startFresh' }));
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  expect(window.localStorage.getItem('studio_draft_v2:me')).toBe(before);
});

it.each([
  ['rated', { rating: 4, wears: [] }, 'other', 'savedSeparately'],
  ['worn', { rating: null, wears: [{ id: 'w1' }] }, 'other', 'savedSeparately'],
  ['neither worn nor rated', { rating: null, wears: [] }, 'saved', 'outfitUpdated'],
])('says where an edit of an outfit that is %s ends up', async (_case, history, id, words) => {
  state.edit = 'saved';
  state.wardrobe.shoes.push({ id: 'runners', type: 'sneakers', name: 'Runners' });
  state.outfit = { id: 'saved', name: 'Look', occasion: 'casual', items: [state.wardrobe.tops[0], state.wardrobe.shoes[0]] };
  state.outfitRecord = { ...history, pieces: [{ id: 'tee', counts: true }, { id: 'boots', counts: true }] };
  state.patch.mockResolvedValue({ id });
  open();
  await waitFor(() => expect(lane('shoes').textContent).toContain('Runners'));
  const first = await openSheet();
  expect(within(first.sheet).queryByText('separates')).toBeNull();
  fireEvent.keyDown(first.box, { key: 'Escape' });
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  swipeTo('shoes', 'Runners');
  await waitFor(() => expect(shown('shoes')).toBe('Runners'));
  const { sheet } = await openSheet();
  expect(within(sheet).queryAllByText('separates')).toHaveLength(words === 'savedSeparately' ? 1 : 0);
  fireEvent.click(within(sheet).getByRole('button', { name: 'saveChanges' }));
  await waitFor(() => expect(state.told).toHaveBeenCalledWith(words));
});

it('starts fresh after a restored draft', async () => {
  state.single = { old: { id: 'old', type: 'shirt', name: 'Old shirt' } };
  draftOf(['old']);
  open();
  await waitFor(() => expect(shown('top')).toBe('Old shirt'));
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  fireEvent.click(await screen.findByRole('button', { name: 'draft.startFresh' }));
  await waitFor(() => expect(shown('top')).toBe('Tee'));
  expect(lane('top').textContent).not.toContain('Old shirt');
});

it('leaves the outfit alone when a row loads while the save dialog is open', async () => {
  const release = gate('shoes');
  open();
  await waitFor(() => expect(shown('top')).toBe('Tee'));
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  const sheet = await screen.findByRole('dialog');
  await release();
  await waitFor(() => expect(lane('shoes').textContent).toContain('Boots'));
  fireEvent.change(within(sheet).getByLabelText(/^name/), { target: { value: 'Friday' } });
  fireEvent.click(within(sheet).getByRole('button', { name: 'casual' }));
  fireEvent.click(within(sheet).getByRole('button', { name: 'save' }));
  await waitFor(() => expect(state.create).toHaveBeenCalled());
  expect(state.create.mock.calls[0][0].items).not.toContain('boots');
});

it('drops a drafted piece it cannot read without an error', async () => {
  state.single = { old: { id: 'old', type: 'shirt', name: 'Old shirt' } };
  draftOf(['old', 'deleted']);
  open();
  await waitFor(() => expect(shown('top')).toBe('Old shirt'));
  expect(screen.queryByRole('alert')).toBeNull();
});

it('keeps a draft none of whose pieces it can read', async () => {
  draftOf(['theirs']);
  open();
  await ready();
  expect(screen.queryByRole('alert')).toBeNull();
  expect(stored().items).toEqual(['theirs']);
});

it('keeps a pinned empty row empty after a reload', async () => {
  state.single = { chinos: { id: 'chinos', type: 'chinos', name: 'Chinos' } };
  draftOf(['chinos'], { held: {}, pins: ['bottom'] });
  open();
  await waitFor(() => expect(screen.getByRole('button', { name: 'remove' })).toBeInTheDocument());
  expect(shown('bottom')).toBe('empty.bottom');
});

it('keeps pins of a draft with every row empty', async () => {
  draftOf([], { held: {}, pins: ['shoes'] });
  open();
  await waitFor(() => expect(within(lane('shoes')).getByRole('button', { name: 'unpin' })).toBeInTheDocument());
  await waitFor(() => expect(lane('shoes').textContent).toContain('Boots'));
  expect(shown('shoes')).toBe('empty.shoes');
});

it('stops asking for pages that add nothing until the person moves', async () => {
  state.wardrobe.tops = [
    { id: 'tee', type: 't-shirt', name: 'Tee' },
    ...Array.from({ length: 79 }, (_, position) => ({ id: `dress-${position}`, type: 'dress', name: `Dress ${position}.` })),
  ];
  state.single = { jeans: { id: 'jeans', type: 'jeans', name: 'Jeans' } };
  draftOf(['jeans'], { held: { bottom: 'jeans' }, pins: ['bottom'] });
  open();
  await waitFor(() => expect(lane('top').textContent).toContain('Tee'));
  const tops = () => state.asked.filter((request) => request.startsWith('tops:')).length;
  await waitFor(() => {
    expect(state.answered).toContain('tops:2');
    expect(lane('top')).toHaveAttribute('aria-busy', 'false');
  });
  expect(tops()).toBe(2);
  swipeTo('top', 'Tee');
  await waitFor(() => expect(tops()).toBe(3));
});

it('announces a piece the person moves to, and nothing before that', async () => {
  open();
  await ready();
  const said = () => lane('top').querySelector('[aria-live="polite"]')!.textContent;
  expect(said()).toBe('');
  fireEvent.click(within(lane('top')).getByRole('button', { name: 'next' }));
  expect(said()).toBe('Polo');
});

async function askAi() {
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  const sheet = await screen.findByRole('dialog');
  fireEvent.click(within(sheet).getByRole('button', { name: 'casual' }));
  fireEvent.click(within(sheet).getByRole('button', { name: 'letAiFinish' }));
  return sheet;
}
async function arrived(what: string) {
  await waitFor(() => expect(state.answered).toContain(what));
  await act(async () => {});
}

it('adds what the AI answers to the outfit it was asked for', async () => {
  open();
  await ready();
  await askAi();
  await waitFor(() => expect(screen.getByRole('button', { name: 'remove', hidden: true })).toBeInTheDocument());
});

it.each(['draft.startFresh', 'Close'])('drops an AI answer that arrives after %s', async (leave) => {
  const release = gate('assist');
  open();
  await ready();
  const sheet = await askAi();
  fireEvent.click(within(sheet).getByRole('button', { name: leave }));
  if (leave === 'Close') swipeTo('top', 'Polo');
  await release();
  await arrived('assist');
  expect(screen.queryByText('Suggested belt')).toBeNull();
  if (leave === 'Close') expect(shown('top')).toContain('Polo');
});

it('cannot start over while a save is on its way', async () => {
  state.saving = true;
  open();
  await ready();
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  expect(within(await screen.findByRole('dialog')).getByRole('button', { name: 'draft.startFresh' })).toBeDisabled();
});

it('says nothing about a deleted drafted piece, under the app query settings', async () => {
  state.single = { old: { id: 'old', type: 'shirt', name: 'Old shirt' } };
  draftOf(['old', 'deleted']);
  render(<QueryClientProvider client={createQueryClient()}><StudioEditorPage /></QueryClientProvider>);
  await waitFor(() => expect(shown('top')).toBe('Old shirt'));
  await act(async () => {});
  expect(state.toast).not.toHaveBeenCalled();
});

it('brings the bottom back when a one-piece is removed from below the rows', () => {
  const dressed = run({ type: 'PICK', piece: jeans }, { type: 'PICK', piece: tee }, { type: 'PIN', row: 'top' }, { type: 'PICK', piece: dress });
  const board = boardReducer(dressed, { type: 'REMOVE', id: 'dress' });
  expect(board.held.bottom).toBe('jeans');
  expect(savedIds(board)).toEqual(['jeans', 'tee']);
});

it('shows a restored piece as it is now, not as it was loaded', async () => {
  state.single = { old: { id: 'old', type: 'shirt', name: 'Old shirt' } };
  draftOf(['old']);
  const client = new QueryClient();
  render(<QueryClientProvider client={client}><StudioEditorPage /></QueryClientProvider>);
  await waitFor(() => expect(shown('top')).toBe('Old shirt'));
  state.single.old = { id: 'old', type: 'shirt', name: 'Renamed shirt' };
  await act(() => client.invalidateQueries({ queryKey: queryKeys.item('old') }));
  await waitFor(() => expect(shown('top')).toBe('Renamed shirt'));
});

it('leaves the chosen piece where it was while a refresh has not found it again', async () => {
  state.wardrobe.tops = ['Tee', 'Polo', 'Henley'].map((name) => ({ id: name, type: 't-shirt', name }));
  const client = new QueryClient();
  render(<QueryClientProvider client={client}><StudioEditorPage /></QueryClientProvider>);
  await ready();
  swipeTo('top', 'Polo');
  refreshWithoutPolo();
  await act(() => client.invalidateQueries({ queryKey: queryKeys.items.all }));
  await waitFor(() => expect(lane('top').textContent).toContain('Vest'));
  expect(order()).toEqual(['empty.top', 'Tee', 'Polo', 'Henley', 'Vest']);
});

/** The list has moved on but the chosen piece still exists, as halfway through a refresh. */
function refreshWithoutPolo() {
  state.single.Polo = { id: 'Polo', type: 't-shirt', name: 'Polo' };
  state.wardrobe.tops = [
    ...state.wardrobe.tops.filter((item) => item.id !== 'Polo'),
    { id: 'Vest', type: 't-shirt', name: 'Vest' },
  ];
}
const order = () => Array.from(lane('top').querySelectorAll('li'), (slide) => slide.textContent);

it('puts the kept piece back where it was when a pinned bottom hides one-pieces', async () => {
  state.wardrobe.tops = [
    { id: 'Dress', type: 'dress', name: 'Dress' },
    ...['Tee', 'Polo', 'Henley'].map((name) => ({ id: name, type: 't-shirt', name })),
  ];
  state.single = { jeans: { id: 'jeans', type: 'jeans', name: 'Jeans' } };
  draftOf(['jeans'], { held: { bottom: 'jeans' }, pins: ['bottom'] });
  const client = new QueryClient();
  render(<QueryClientProvider client={client}><StudioEditorPage /></QueryClientProvider>);
  await waitFor(() => expect(lane('top').textContent).toContain('Henley'));
  swipeTo('top', 'Polo');
  refreshWithoutPolo();
  await act(() => client.invalidateQueries({ queryKey: queryKeys.items.all }));
  await waitFor(() => expect(lane('top').textContent).toContain('Vest'));
  expect(order()).toEqual(['empty.top', 'Tee', 'Polo', 'Henley', 'Vest']);
});

it.each([
  ['archived', () => { state.single.polo = { id: 'polo', type: 'polo', name: 'Polo', is_archived: true } as never; }],
  ['deleted', () => {}],
])('takes a chosen piece that was %s out of its row and says so', async (_, go) => {
  const client = new QueryClient();
  render(<QueryClientProvider client={client}><StudioEditorPage /></QueryClientProvider>);
  await ready();
  swipeTo('top', 'Polo');
  state.wardrobe.tops = state.wardrobe.tops.filter((item) => item.id !== 'polo');
  go();
  await act(() => client.invalidateQueries());
  await waitFor(() => expect(shown('top')).toBe('empty.top'));
  expect(screen.getByText('gone')).toBeInTheDocument();
  expect(order()).not.toContain('Polo');
  expect((await save()).items).not.toContain('polo');
});

it('lets nothing take the place of a piece that leaves while the save sheet is open', async () => {
  const client = new QueryClient();
  render(<QueryClientProvider client={client}><StudioEditorPage /></QueryClientProvider>);
  await ready();
  swipeTo('top', 'Dress');
  expect(lane('bottom')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  const sheet = await screen.findByRole('dialog');
  state.single.dress = { id: 'dress', type: 'dress', name: 'Dress', is_archived: true } as never;
  await act(() => client.invalidateQueries({ queryKey: queryKeys.item('dress') }));
  await within(sheet).findByText('gone');
  // The jeans are still owed, so the draft keeps them.
  expect(stored().items.sort()).toEqual(['boots', 'jacket', 'jeans']);
  fireEvent.click(within(sheet).getByRole('button', { name: 'Close' }));
  await waitFor(() => expect(shown('bottom')).toBe('Jeans'));
  expect(stored().items.sort()).toEqual(['boots', 'jacket', 'jeans']);
});

it('says a piece could not be checked, from the first read until a good one', async () => {
  state.broken = ['tee'];
  const client = new QueryClient();
  render(<QueryClientProvider client={client}><StudioEditorPage /></QueryClientProvider>);
  await ready();
  expect(await screen.findByText('unchecked')).toBeInTheDocument();
  state.broken = [];
  await act(() => client.invalidateQueries({ queryKey: queryKeys.item('tee') }));
  await waitFor(() => expect(screen.queryByText('unchecked')).toBeNull());
  expect(shown('top')).toBe('Tee');
});

it('starts afresh when a second account arrives after a lost session', async () => {
  const client = new QueryClient();
  const page = () => <QueryClientProvider client={client}><StudioEditorPage /></QueryClientProvider>;
  const view = render(page());
  await ready();
  swipeTo('top', 'Polo');
  Object.assign(sessionMock, { status: 'unauthenticated', data: null });
  view.rerender(page());
  Object.assign(sessionMock, { status: 'authenticated', data: { user: { id: 'other' }, expires: '' } });
  view.rerender(page());
  await ready();
  expect(shown('top')).not.toContain('Polo');
});

it('keeps what was built before the account was known, over the stored draft', async () => {
  window.localStorage.setItem('studio_draft_v2:me', JSON.stringify({ items: ['boots'], name: '', occasion: null, timestamp: Date.now() }));
  state.single = { boots: { id: 'boots', type: 'boots', name: 'Boots' } };
  const session = sessionMock.data;
  Object.assign(sessionMock, { status: 'unauthenticated', data: null });
  const client = new QueryClient();
  const page = () => <QueryClientProvider client={client}><StudioEditorPage /></QueryClientProvider>;
  const view = render(page());
  await ready();
  swipeTo('top', 'Polo');
  Object.assign(sessionMock, { status: 'authenticated', data: session });
  view.rerender(page());
  await act(async () => {});
  expect(shown('top')).toContain('Polo');
  expect(JSON.parse(window.localStorage.getItem('studio_draft_v2:me')!).items).toContain('polo');
});

it('takes the try of one account away when another signs in', async () => {
  const client = new QueryClient();
  const page = () => <QueryClientProvider client={client}><LightboxProvider><StudioEditorPage /></LightboxProvider></QueryClientProvider>;
  const view = render(page());
  await ready();
  fireEvent.click(screen.getByRole('button', { name: 'seeOnMe' }));
  await screen.findByRole('img', { name: 'preview' });
  sessionMock.data = { user: { id: 'other' }, expires: '' } as typeof sessionMock.data;
  view.rerender(page());
  await ready();
  expect(screen.queryByRole('img', { name: 'preview' })).toBeNull();
});

it('turns See it on me off while a wished-for piece is in the edited outfit', async () => {
  state.edit = 'wished';
  state.outfit = { id: 'wished', name: 'Wished', occasion: 'casual', unowned_item_ids: ['jeans'], items: [
    { id: 'tee', type: 't-shirt', name: 'Tee' }, { id: 'jeans', type: 'jeans', name: 'Jeans' },
  ] };
  open();
  await waitFor(() => expect(shown('top')).toBe('Tee'));
  swipeTo('top', 'Polo');
  const see = screen.getByRole('button', { name: 'seeOnMe' });
  expect(see).toBeDisabled();
  expect(screen.getByText('cards.unbought')).toBeInTheDocument();
  fireEvent.click(see);
  fireEvent.click(screen.getByRole('button', { name: 'typeAPiece' }));
  expect(screen.getByRole('button', { name: 'seeOnMe' })).toBeDisabled();
  expect(screen.getByText('cards.unbought')).toBeInTheDocument();
  expect(state.tried).toBe(0);
});

it('brings back after a reload the bottom still owed to the outfit', async () => {
  const client = new QueryClient();
  const view = render(<QueryClientProvider client={client}><StudioEditorPage /></QueryClientProvider>);
  await ready();
  swipeTo('top', 'Dress');
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  const sheet = await screen.findByRole('dialog');
  state.single.dress = { id: 'dress', type: 'dress', name: 'Dress', is_archived: true } as never;
  await act(() => client.invalidateQueries({ queryKey: queryKeys.item('dress') }));
  await within(sheet).findByText('gone');
  view.unmount();
  open();
  await waitFor(() => expect(shown('bottom')).toBe('Jeans'));
});

it('keeps one bottom in the draft when the AI adds one while another is still owed', async () => {
  state.single.chinos = { id: 'chinos', type: 'chinos', name: 'Chinos' };
  state.suggested = [state.single.chinos];
  const client = new QueryClient();
  const view = render(<QueryClientProvider client={client}><StudioEditorPage /></QueryClientProvider>);
  await ready();
  swipeTo('top', 'Dress');
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  const sheet = await screen.findByRole('dialog');
  state.single.dress = { id: 'dress', type: 'dress', name: 'Dress', is_archived: true } as never;
  await act(() => client.invalidateQueries({ queryKey: queryKeys.item('dress') }));
  await within(sheet).findByText('gone');
  fireEvent.click(within(sheet).getByRole('button', { name: 'casual' }));
  fireEvent.click(within(sheet).getByRole('button', { name: 'letAiFinish' }));
  await waitFor(() => expect(stored().items).toContain('chinos'));
  expect(stored().items).not.toContain('jeans');
  view.unmount();
  open();
  await waitFor(() => expect(shown('bottom')).toBe('Chinos'));
  expect(screen.queryByText('Jeans', { selector: 'button span' })).toBeNull();
});

it('asks again about a piece that reads as gone after a check that failed', async () => {
  const client = new QueryClient();
  render(<QueryClientProvider client={client}><StudioEditorPage /></QueryClientProvider>);
  await ready();
  swipeTo('top', 'Polo');
  await waitFor(() => expect(state.answered).toContain('polo'));
  await act(async () => {});
  const read = () => act(() => client.invalidateQueries({ queryKey: queryKeys.item('polo') }));
  state.reads.polo = ['gone', 'broken'];
  await read();
  await screen.findByText('unchecked');
  state.reads.polo = ['gone', 'gone'];
  await read();
  await screen.findByText('gone');
  expect(shown('top')).toBe('empty.top');
});

it('links from the typing screen too, for an unchanged outfit with a wished-for piece', async () => {
  state.edit = 'wished';
  state.outfit = { id: 'wished', name: 'Wished', occasion: 'casual', unowned_item_ids: ['jeans'], items: [
    { id: 'tee', type: 't-shirt', name: 'Tee' }, { id: 'jeans', type: 'jeans', name: 'Jeans' },
  ] };
  open();
  await waitFor(() => expect(shown('top')).toBe('Tee'));
  fireEvent.click(screen.getByRole('button', { name: 'typeAPiece' }));
  expect(screen.getByRole('link', { name: 'seeOnMe' })).toHaveAttribute('href', '/dashboard/outfits/wished');
  expect(screen.queryByRole('button', { name: 'seeOnMe' })).toBeNull();
});

it('uncovers the header and the bar for a picture opened while typing on a phone', async () => {
  vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener: () => {}, removeEventListener: () => {} }));
  render(<QueryClientProvider client={new QueryClient()}><nav>places</nav><LightboxProvider><StudioEditorPage /></LightboxProvider></QueryClientProvider>);
  await ready();
  fireEvent.click(screen.getByRole('button', { name: 'typeAPiece' }));
  expect(screen.getByText('places')).toHaveAttribute('inert');
  fireEvent.click(screen.getByRole('button', { name: 'seeOnMe' }));
  await screen.findByRole('img', { name: 'preview' });
  expect(screen.getByText('places')).not.toHaveAttribute('inert');
  vi.unstubAllGlobals();
});

it('keeps the same outfit when a merge adds nothing, so a later answer still lands', () => {
  const board = run({ type: 'PICK', piece: tee }, { type: 'PICK', piece: jeans });
  const from = board.studio.items;
  const first = boardReducer(board, { type: 'MERGE', items: [...from], from });
  const second = boardReducer(first, { type: 'MERGE', items: [...from, coat], from });
  expect(savedIds(second)).toEqual(['coat', 'jeans', 'tee']);
});

describe('row of a type', () => {
  // The layer test below is a copy of group_of_type in backend/app/utils/item_search.py.
  it('agrees with a copy of the groups the items route filters by', () => {
    const vocabulary = JSON.parse(readFileSync('../backend/app/data/garment_vocabulary.json', 'utf8'));
    for (const entry of vocabulary.types as { value: string; role: string; needs_base_top?: boolean }[]) {
      const layer = entry.needs_base_top || ['mid_layer', 'suit', 'outer_layer'].includes(entry.role);
      const row = layer ? 'layer'
        : ['full_body', 'base_top'].includes(entry.role) ? 'top'
        : ['bottom', 'legwear'].includes(entry.role) ? 'bottom'
        : entry.role === 'footwear' ? 'shoes' : null;
      expect([entry.value, rowOfType(entry.value)]).toEqual([entry.value, row]);
    }
  });
});

it('never shows one account the outfit another left half built', async () => {
  window.localStorage.setItem('studio_draft_v2:other', JSON.stringify({ items: ['jeans'], name: '', occasion: null, timestamp: Date.now() }));
  window.localStorage.setItem('studio_draft_v1', JSON.stringify({ items: ['jeans'], name: '', occasion: null, timestamp: Date.now() }));
  open();
  await ready();
  expect(screen.queryByRole('button', { name: 'draft.startFresh' })).toBeNull();
  expect(window.localStorage.getItem('studio_draft_v1')).toBeNull();
  expect(window.localStorage.getItem('studio_draft_v2:other')).not.toBeNull();
});

it('starts afresh when another account signs in while Build is open', async () => {
  window.localStorage.setItem('studio_draft_v2:other', JSON.stringify({ items: ['boots'], name: 'Theirs', occasion: null, timestamp: Date.now() }));
  state.single = { boots: { id: 'boots', type: 'boots', name: 'Boots' } };
  const client = new QueryClient();
  const page = () => <QueryClientProvider client={client}><StudioEditorPage /></QueryClientProvider>;
  const view = render(page());
  await ready();
  swipeTo('top', 'Polo');
  await waitFor(() => expect(JSON.parse(window.localStorage.getItem('studio_draft_v2:me')!).items).toContain('polo'));
  sessionMock.data = { user: { id: 'other' }, expires: '' } as typeof sessionMock.data;
  view.rerender(page());
  await waitFor(() => expect(shown('shoes')).toBe('Boots'));
  expect(shown('top')).not.toContain('Polo');
  expect(JSON.parse(window.localStorage.getItem('studio_draft_v2:other')!).items).not.toContain('polo');
  expect(JSON.parse(window.localStorage.getItem('studio_draft_v2:other')!).items).toContain('boots');
});

it('keeps the edits of an outfit while the session is gone for a moment', async () => {
  const client = new QueryClient();
  const page = () => <QueryClientProvider client={client}><StudioEditorPage /></QueryClientProvider>;
  const view = render(page());
  await ready();
  swipeTo('top', 'Polo');
  const session = sessionMock.data;
  Object.assign(sessionMock, { status: 'unauthenticated', data: null });
  view.rerender(page());
  expect(shown('top')).toContain('Polo');
  Object.assign(sessionMock, { status: 'authenticated', data: session });
  view.rerender(page());
  expect(shown('top')).toContain('Polo');
});

describe('opened to plan a day', () => {
  const dayBox = async () => within((await openSheet()).sheet).getByLabelText('day') as HTMLInputElement;

  it('is set to that day, keeps the draft, and returns to the day once saved', async () => {
    state.day = '2026-12-25';
    window.localStorage.setItem('studio_draft_v2:me', JSON.stringify({ items: ['polo', 'jeans'], name: '', occasion: null, timestamp: Date.now() }));
    open();
    await waitFor(() => expect(shown('top')).toContain('Polo'));
    const box = await dayBox();
    expect(box.value).toBe('2026-12-25');
    saveFrom(screen.getByRole('dialog'));
    const sent = await saved();
    // Saved without the day, which the plan route then gives it under its own rules.
    expect(sent.scheduled_for).toBeNull();
    expect(sent.mark_worn).toBe(false);
    expect(sent.items).toEqual(expect.arrayContaining(['polo', 'jeans']));
    await waitFor(() => expect(state.went.mock.calls).toEqual([['replace', '/dashboard/plan?date=2026-12-25']]));
    expect(state.plan.mock.calls).toEqual([[{ outfit_id: 'saved', date: '2026-12-25' }]]);
    expect(state.toast).not.toHaveBeenCalled();
  });
  it.each([
    [409, 'OUTFIT_MARKED_NEVER', 'never'],
    [403, 'OUTFIT_ITEM_OWNERSHIP', 'unavailable'],
    [500, undefined, 'failed'],
  ])('keeps the saved outfit and says why when the plan is refused with %s %s', async (status, code, line) => {
    state.day = '2026-12-25';
    state.plan.mockRejectedValue(new ApiError('raw server words', status, { detail: { error_code: code } }));
    open();
    await ready();
    await openSheet();
    saveFrom(screen.getByRole('dialog'));
    await waitFor(() => expect(state.went.mock.calls).toEqual([['replace', '/dashboard/plan?date=2026-12-25']]));
    expect(state.toast.mock.calls).toEqual([[line]]);
    expect(state.told).toHaveBeenCalledWith('savedToLookbook');
    expect(state.create).toHaveBeenCalledTimes(1);
    expect(window.localStorage.getItem('studio_draft_v2:me')).toBeNull();
  });
  it('steps back to the day it was opened from, so that Back leaves it', async () => {
    const entries = [{ url: 'http://localhost/dashboard' }, { url: 'http://localhost/dashboard/plan?date=2026-12-25' }, { url: 'http://localhost/dashboard/outfits/new?day=2026-12-25' }];
    vi.stubGlobal('navigation', { entries: () => entries, currentEntry: { index: 2 } });
    state.day = '2026-12-25';
    open();
    await ready();
    await openSheet();
    saveFrom(screen.getByRole('dialog'));
    await waitFor(() => expect(state.went.mock.calls).toEqual([['back']]));
    vi.unstubAllGlobals();
  });
  it('offers I wore this only for today or a past day', async () => {
    state.day = '2026-12-25';
    open();
    await ready();
    const box = await dayBox();
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    fireEvent.change(box, { target: { value: '2026-12-23' } });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.change(box, { target: { value: '2026-12-26' } });
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    saveFrom(screen.getByRole('dialog'));
    expect((await saved()).mark_worn).toBe(false);
  });
  it('returns to the day chosen in its place', async () => {
    state.day = '2026-12-25';
    open();
    await ready();
    fireEvent.change(await dayBox(), { target: { value: '2026-12-26' } });
    saveFrom(screen.getByRole('dialog'));
    expect((await saved()).scheduled_for).toBeNull();
    await waitFor(() => expect(state.plan).toHaveBeenCalledWith({ outfit_id: 'saved', date: '2026-12-26' }));
    await waitFor(() => expect(state.went).toHaveBeenCalledWith('replace', '/dashboard/plan?date=2026-12-26'));
  });
  it('refuses a day too far ahead to plan', async () => {
    open();
    await ready();
    const box = await dayBox();
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'casual' }));
    expect(box).toHaveAttribute('max', '2027-12-24');
    fireEvent.change(box, { target: { value: '2027-12-25' } });
    expect(screen.getByText('dayTooFar')).toBeInTheDocument();
    expect(within(screen.getByRole('dialog')).getByRole('button', { name: 'save' })).toBeDisabled();
    fireEvent.change(box, { target: { value: '2027-12-24' } });
    expect(screen.queryByText('dayTooFar')).not.toBeInTheDocument();
    expect(within(screen.getByRole('dialog')).getByRole('button', { name: 'save' })).toBeEnabled();
  });
  it('goes nowhere when the plan is answered after Build was left', async () => {
    let answer = () => {};
    state.plan.mockImplementation(() => new Promise((resolve) => { answer = () => resolve({ id: 's-saved' }); }));
    state.day = '2026-12-25';
    const view = open();
    await ready();
    await openSheet();
    saveFrom(screen.getByRole('dialog'));
    await waitFor(() => expect(state.plan).toHaveBeenCalled());
    view.unmount();
    await act(async () => { answer(); await new Promise((resolve) => setImmediate(resolve)); });
    expect(state.went).not.toHaveBeenCalled();
  });
  it('goes to Outfits as before when the day was cleared', async () => {
    state.day = '2026-12-25';
    open();
    await ready();
    const box = await dayBox();
    fireEvent.change(box, { target: { value: '' } });
    expect(box.value).toBe('');
    saveFrom(screen.getByRole('dialog'));
    expect((await saved()).scheduled_for).toBeNull();
    await waitFor(() => expect(state.went.mock.calls).toEqual([['push', '/dashboard/outfits?filter=my-looks']]));
    expect(state.plan).not.toHaveBeenCalled();
  });
  it.each(['soon', '2026-02-30', '2026-12-23', '2026-12-01', '2027-12-25'])('ignores "%s" as a day', async (day) => {
    state.day = day;
    open();
    await ready();
    expect((await dayBox()).value).toBe('');
  });
});
