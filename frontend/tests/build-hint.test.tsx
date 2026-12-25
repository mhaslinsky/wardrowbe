import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import StudioEditorPage from '@/app/dashboard/outfits/new/page';
import { boardReducer, EMPTY_BOARD } from '@/components/look/build/board';
import type { BuildPiece } from '@/components/look/build/pieces';
import { useHint } from '@/components/look/build/use-hint';
import { ApiError } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import { createQueryClient } from '@/lib/query-client';
import { sessionMock } from './setup';

type Answer = { hints: { code: string; asked_by: string; broken_by: string | null; fixes: BuildPiece[] }[] };

const state = vi.hoisted(() => ({
  /** The pieces of every question about hints, and what answers it. */
  asked: [] as string[],
  answer: (async () => ({ hints: [] })) as (pieces: string) => Promise<unknown>,
  patch: vi.fn(),
  toast: vi.fn(),
  outfit: {} as Record<string, unknown>,
}));

// The words with what is filled in, so that two pairs can be told apart.
vi.mock('next-intl', () => ({
  useLocale: () => 'en',
  useFormatter: () => ({ number: String, list: (parts: string[]) => parts.join(', ') }),
  useTranslations: () => Object.assign(
    (key: string, values?: Record<string, unknown>) => (values ? `${key} ${Object.values(values).join(' ')}` : key),
    { has: () => true }
  ),
}));
vi.mock('sonner', () => ({ toast: { error: state.toast, success: vi.fn(), info: vi.fn() } }));
vi.mock('next/image', () => ({ default: ({ fill, ...props }: any) => <img {...props} /> }));
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn() }),
  useSearchParams: () => new URLSearchParams('edit=saved'),
}));
vi.mock('@/lib/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/lib/api')>(),
  api: {
    get: async (url: string) => {
      if (url === '/items') return { items: [], page: 1, has_more: false, total: 0, page_size: 20 };
      if (!url.startsWith('/outfit-hints?')) return { id: url.split('/').pop(), type: 'socks', name: url.split('/').pop() };
      const pieces = new URLSearchParams(url.split('?')[1]).getAll('items').join();
      state.asked.push(pieces);
      return state.answer(pieces);
    },
  },
}));
vi.mock('@/lib/hooks/use-outfits', () => ({
  useOutfit: () => ({ data: state.outfit, isLoading: false, isError: false, error: null, refetch: vi.fn() }),
}));
vi.mock('@/lib/hooks/use-outfit-record', () => ({ useOutfitRecord: () => ({ data: undefined }) }));
vi.mock('@/lib/hooks/use-studio', () => ({
  useCreateStudioOutfit: () => ({ mutateAsync: vi.fn(), isPending: false }),
  usePatchOutfit: () => ({ mutateAsync: state.patch, isPending: false }),
}));
vi.mock('@/lib/hooks/use-user', () => ({ useUserToday: () => () => '2026-12-25' }));
vi.mock('@/components/shared/clone-to-lookbook-dialog', () => ({ CloneToLookbookDialog: () => null }));

const piece = (id: string, type: string): BuildPiece => ({ id, type, name: id, image_url: `/${id}.png` }) as BuildPiece;
const PANTS = piece('pants', 'pants'), LOW = piece('low', 'socks'), TEE = piece('tee', 't-shirt');
const CREW = piece('crew', 'socks'), KNEE = piece('knee', 'socks');
const rideUp = (...socks: BuildPiece[]): Answer => ({ hints: [{ code: 'cropped_bottom', asked_by: 'pants', broken_by: 'low', fixes: socks }] });
const BELT = piece('belt', 'belt'), TIE = piece('tie', 'tie');
const never = (asked_by: string, broken_by: string, ...fixes: BuildPiece[]): Answer => ({ hints: [{ code: 'never_with', asked_by, broken_by, fixes }] });
const wearWith = (asked_by: string, ...fixes: BuildPiece[]): Answer => ({ hints: [{ code: 'wear_with', asked_by, broken_by: null, fixes }] });
// Only the longest a broken run may hang.
const HANG = { timeout: 5000 };
const pageClient = { current: createQueryClient() };
const wrapper = ({ children }: { children: React.ReactNode }) => (
  <QueryClientProvider client={pageClient.current}>{children}</QueryClientProvider>
);

beforeEach(() => {
  Object.assign(sessionMock, { status: 'authenticated', data: { user: { id: 'me' }, expires: '' } });
  pageClient.current = createQueryClient();
  state.asked = [];
  state.answer = async () => ({ hints: [] });
  state.patch.mockReset().mockResolvedValue({ id: 'saved' });
  state.toast.mockReset();
  state.outfit = { id: 'saved', name: 'Friday', occasion: 'casual', items: [TEE, PANTS, LOW] };
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe('asking for a hint', () => {
  beforeEach(() => void vi.useFakeTimers());
  const ask = (items: BuildPiece[]) => {
    const client = createQueryClient();
    return renderHook(({ items }) => useHint(items), {
      initialProps: { items },
      wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
    });
  };
  /** Moves the clock, then lets the question that starts and its answer land. */
  const pass = async (time: number) => {
    for (const step of [time, 1, 1]) await act(() => vi.advanceTimersByTimeAsync(step));
  };

  it('waits until the pieces have stopped changing', async () => {
    const { rerender } = ask([PANTS, LOW]);
    await pass(300);
    rerender({ items: [PANTS, LOW, TEE] });
    await pass(300);
    expect(state.asked).toEqual([]);
    await pass(200);
    expect(state.asked).toEqual(['low,pants,tee']);
  });

  it('drops an answer that arrives after the pieces changed', async () => {
    const waiting: Record<string, (answer: Answer) => void> = {};
    state.answer = (pieces) => new Promise((resolve) => { waiting[pieces] = resolve; });
    const { result, rerender } = ask([PANTS, LOW]);
    await pass(500);
    rerender({ items: [TEE, LOW] });
    await pass(500);
    expect(state.asked).toEqual(['low,pants', 'low,tee']);
    waiting['low,pants'](rideUp(CREW));
    await pass(0);
    expect(result.current.hint).toBeNull();
    waiting['low,tee']({ hints: [{ ...rideUp(KNEE).hints[0], code: 'boots' }] });
    await pass(0);
    expect(result.current.hint?.text).toBe('boots');
  });

  it('takes the hint away the moment the pieces change', async () => {
    state.answer = async () => rideUp(CREW);
    const { result, rerender } = ask([PANTS, LOW]);
    await pass(500);
    expect(result.current.hint).toMatchObject({ text: 'croppedBottom', brokenBy: 'low', fitting: [{ id: 'crew' }] });
    rerender({ items: [TEE, LOW] });
    expect(result.current.hint).toBeNull();
  });

  it('stays quiet when the question fails', async () => {
    state.answer = async () => { throw new ApiError('broken', 500, {}); };
    const { result } = ask([PANTS, LOW]);
    await pass(500);
    await pass(5000);
    expect(state.asked).toEqual(['low,pants']);
    expect(result.current.hint).toBeNull();
    expect(state.toast).not.toHaveBeenCalled();
  });

  it('asks nothing without pieces', async () => {
    ask([]);
    await pass(500);
    expect(state.asked).toEqual([]);
  });

  it('keeps no place without socks until a piece turns out to have a rule, then while it is worn', async () => {
    const { result, rerender } = ask([PANTS, TEE]);
    await pass(500);
    expect(state.asked).toEqual(['pants,tee']);
    expect(result.current.hasPlace).toBe(false);
    state.answer = async (pieces) => (pieces.includes('belt') ? never('tee', 'belt') : { hints: [] });
    rerender({ items: [PANTS, TEE, BELT] });
    expect(result.current.hasPlace).toBe(false);
    await pass(500);
    expect(result.current).toMatchObject({ hasPlace: true, hint: { text: 'neverWith', askedBy: 'tee', brokenBy: 'belt' } });
    rerender({ items: [PANTS, TEE] });
    expect(result.current).toMatchObject({ hasPlace: true, hint: null });
    rerender({ items: [PANTS, BELT] });
    expect(result.current.hasPlace).toBe(false);
  });

  it('passes over a code it has no words for', async () => {
    const unknown = { code: 'from_later', asked_by: 'pants', broken_by: 'low', fixes: [CREW] };
    state.answer = async () => ({ hints: [unknown] });
    const { result, rerender } = ask([PANTS, LOW]);
    await pass(500);
    expect(result.current.hint).toBeNull();
    state.answer = async () => ({ hints: [unknown, { ...unknown, code: 'boots' }] });
    rerender({ items: [PANTS, LOW, TEE] });
    await pass(500);
    expect(result.current.hint?.text).toBe('boots');
  });

  it('stays hidden until the pieces change, and comes back for the same ones later', async () => {
    state.answer = async () => rideUp(CREW);
    const { result, rerender } = ask([PANTS, LOW]);
    await pass(500);
    act(() => result.current.hide());
    rerender({ items: [LOW, PANTS] });
    await pass(500);
    expect(result.current.hint).toBeNull();
    rerender({ items: [PANTS, LOW, TEE] });
    await pass(500);
    expect(result.current.hint).not.toBeNull();
    act(() => result.current.hide());
    rerender({ items: [PANTS, LOW] });
    await pass(500);
    expect(result.current.hint).not.toBeNull();
  });
});

describe('the bubble in Build', () => {
  const WORDS = 'hints.croppedBottom';
  const bubble = () => screen.findByRole('group', { name: WORDS }, HANG);
  const place = () => document.querySelector('[data-hint-place]');
  async function savedPieces() {
    fireEvent.click(screen.getByRole('button', { name: 'save' }));
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'saveChanges' }));
    await waitFor(() => expect(state.patch).toHaveBeenCalled(), HANG);
    return state.patch.mock.calls[0][0].payload.items;
  }

  it('shows the pairs that fit as pictures and swaps one in for the pair that broke the rule', async () => {
    state.answer = async (pieces) => (pieces.includes('low') ? rideUp(CREW, KNEE) : { hints: [] });
    render(<StudioEditorPage />, { wrapper });
    const shown = await bubble();
    expect(screen.getByRole('status')).toHaveTextContent(WORDS);
    expect(shown.querySelector('img')).toBeNull();
    fireEvent.click(within(shown).getByRole('button', { name: WORDS }), { detail: 1 });
    expect(Array.from(shown.querySelectorAll('img'), (image) => image.getAttribute('src'))).toEqual(['/crew.png', '/knee.png']);
    fireEvent.click(within(shown).getAllByRole('button', { name: /^hints.swapIn/ })[1], { detail: 1 });
    expect(screen.queryByRole('group', { name: WORDS })).toBeNull();
    expect(screen.getByText('knee')).toBeInTheDocument();
    expect(screen.queryByText('low')).toBeNull();
    await waitFor(() => expect(state.asked.at(-1)).toBe('knee,pants,tee'), HANG);
    expect(await savedPieces()).toEqual(['tee', 'pants', 'knee']);
  });

  it('goes on with the keyboard: to the first picture, then to the freed place', async () => {
    state.answer = async (pieces) => (pieces.includes('low') ? rideUp(CREW, KNEE) : { hints: [] });
    render(<StudioEditorPage />, { wrapper });
    const shown = await bubble();
    fireEvent.click(within(shown).getByRole('button', { name: WORDS }));
    const first = within(shown).getAllByRole('button', { name: /^hints.swapIn/ })[0];
    expect(first).toHaveFocus();
    fireEvent.click(first);
    expect(place()).toHaveFocus();
  });

  it('shows only the sentence when no pair fits, and saving works while it is open', async () => {
    state.answer = async () => rideUp();
    render(<StudioEditorPage />, { wrapper });
    const shown = await bubble();
    expect(within(shown).getByText(WORDS).tagName).toBe('P');
    expect(within(shown).getAllByRole('button')).toHaveLength(1);
    expect(await savedPieces()).toEqual(['tee', 'pants', 'low']);
  });

  it('goes back to the sentence when the open pictures are no longer on offer', async () => {
    state.answer = async () => rideUp(CREW);
    render(<StudioEditorPage />, { wrapper });
    fireEvent.click(within(await bubble()).getByRole('button', { name: WORDS }), { detail: 1 });
    state.answer = async () => rideUp();
    await act(() => pageClient.current.refetchQueries({ queryKey: queryKeys.outfitHints('low,pants,tee') }));
    expect(within(await bubble()).getByText(WORDS).tagName).toBe('P');
  });

  it('tells pairs without a name, or with the same one, apart', async () => {
    const unnamed = (id: string, primary_color: string, subtype: string) => ({ ...piece(id, 'socks'), name: null, primary_color, subtype });
    state.answer = async () => rideUp(
      unnamed('one', 'navy', 'crew'), unnamed('two', 'black', 'crew'), unnamed('three', 'black', 'dress'), unnamed('four', 'black', 'dress'),
      { ...CREW, name: 'Wool' }, { ...KNEE, name: 'Wool' }
    );
    render(<StudioEditorPage />, { wrapper });
    const shown = await bubble();
    fireEvent.click(within(shown).getByRole('button', { name: WORDS }), { detail: 1 });
    const names = within(shown).getAllByRole('button', { name: /^hints.swapIn/ }).map((button) => button.getAttribute('aria-label'));
    expect(names[0]).toContain('navy');
    expect(names[2]).toContain('dress');
    expect(names[4]).toBe('hints.swapIn Wool');
    expect(new Set(names).size).toBe(6);
  });

  it.each([[300, false], [340, false], [400, false], [440, true]])('keeps a line for it while typing on a phone %i px tall: %s', async (height, kept) => {
    const matchMedia = window.matchMedia;
    window.matchMedia = ((query: string) => ({ ...matchMedia(query), matches: true })) as typeof matchMedia;
    vi.stubGlobal('visualViewport', Object.assign(new EventTarget(), { height, offsetTop: 0 }));
    try {
      render(<StudioEditorPage />, { wrapper });
      fireEvent.click(await screen.findByRole('button', { name: 'typeAPiece' }));
      expect(!!place()).toBe(kept);
    } finally {
      window.matchMedia = matchMedia;
      vi.unstubAllGlobals();
    }
  });

  it('is put away with its close button', async () => {
    state.answer = async () => rideUp(CREW);
    render(<StudioEditorPage />, { wrapper });
    fireEvent.click(within(await bubble()).getByRole('button', { name: 'hints.hide' }));
    expect(screen.queryByRole('group', { name: WORDS })).toBeNull();
    expect(place()).toBeInTheDocument();
  });

  it('keeps its place free before the answer, and saving does not wait for one', async () => {
    state.answer = () => new Promise(() => {});
    render(<StudioEditorPage />, { wrapper });
    await waitFor(() => expect(state.asked).toEqual(['low,pants,tee']), HANG);
    expect(place()).toBeInTheDocument();
    expect(await savedPieces()).toEqual(['tee', 'pants', 'low']);
    cleanup();
    state.outfit = { ...state.outfit, items: [TEE, PANTS] };
    render(<StudioEditorPage />, { wrapper });
    await screen.findByRole('button', { name: 'save' });
    expect(place()).toBeNull();
  });

  it('swaps while typing too, and leaves the cursor in the box', async () => {
    state.answer = async (pieces) => (pieces.includes('low') ? rideUp(CREW) : { hints: [] });
    render(<StudioEditorPage />, { wrapper });
    fireEvent.click(await screen.findByRole('button', { name: 'typeAPiece' }));
    const shown = await bubble();
    fireEvent.click(within(shown).getByRole('button', { name: WORDS }), { detail: 1 });
    const pair = within(shown).getByRole('button', { name: /^hints.swapIn/ });
    // False says that the page kept the browser from moving the focus.
    expect(fireEvent.mouseDown(pair)).toBe(false);
    fireEvent.click(pair, { detail: 1 });
    expect(screen.getByRole('textbox')).toHaveFocus();
    expect(within(screen.getByRole('list', { name: 'tray' })).getByText('crew')).toBeInTheDocument();
  });
});

describe("a person's own rules in Build", () => {
  const bubble = (name: string) => screen.findByRole('group', { name }, HANG);
  const names = () => screen.getAllByRole('button', { name: /^remove / }).map((button) => button.getAttribute('aria-label')!.slice(7));
  async function pick(words: string, button: string) {
    const shown = await bubble(words);
    fireEvent.click(within(shown).getByRole('button', { name: words }), { detail: 1 });
    fireEvent.click(within(shown).getByRole('button', { name: button }), { detail: 1 });
  }

  it('swaps the piece in a row for one that may be worn', async () => {
    const chinos = piece('chinos', 'chinos');
    state.outfit = { ...state.outfit, items: [TEE, PANTS] };
    state.answer = async (pieces) => (pieces.includes('pants') ? never('tee', 'pants', chinos) : { hints: [] });
    render(<StudioEditorPage />, { wrapper });
    await pick('hints.neverWith tee pants', 'hints.swapIn chinos');
    await waitFor(() => expect(state.asked.at(-1)).toBe('chinos,tee'), HANG);
  });

  it('says which pin stops a swap, and takes it back when the pin is loose', async () => {
    state.outfit = { ...state.outfit, items: [TEE, PANTS] };
    state.answer = async () => never('tee', 'pants', piece('chinos', 'chinos'));
    render(<StudioEditorPage />, { wrapper });
    const pin = (await screen.findAllByRole('button', { name: /^pin/ }))[2];
    fireEvent.click(pin);
    await pick('hints.neverWith tee pants', 'hints.swapIn chinos');
    expect(screen.getByText('pinnedFirst pants')).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'hints.neverWith tee pants' })).toBeNull();
    fireEvent.click(pin);
    await bubble('hints.neverWith tee pants');
  });

  it('adds the piece to wear with it in place of the one worn there, with Undo', async () => {
    state.outfit = { ...state.outfit, items: [TEE, PANTS, piece('red', 'tie')] };
    state.answer = async (pieces) => (pieces.includes('red') ? wearWith('tee', TIE) : { hints: [] });
    render(<StudioEditorPage />, { wrapper });
    await pick('hints.wearWith tee tie', 'addPiece tie');
    expect(names()).toEqual(['tie']);
    expect(screen.getByText('replaced red')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'undo' }));
    expect(names()).toEqual(['red']);
  });

  it('takes Undo away once a row is pinned, so the pin stays on the piece the person sees', async () => {
    state.outfit = { ...state.outfit, items: [TEE, PANTS] };
    const chinos = piece('chinos', 'chinos');
    state.answer = async (pieces) => (pieces.includes('pants') ? wearWith('tee', chinos) : { hints: [] });
    render(<StudioEditorPage />, { wrapper });
    await pick('hints.wearWith tee chinos', 'addPiece chinos');
    expect(screen.getByRole('button', { name: 'undo' })).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole('button', { name: /^pin/ })[2]);
    expect(screen.queryByRole('button', { name: 'undo' })).toBeNull();
  });

  it('forgets a refused pick when the outfit changes, also when it changes back', async () => {
    state.outfit = { ...state.outfit, items: [TEE, PANTS] };
    state.answer = async () => never('tee', 'pants', piece('chinos', 'chinos'));
    render(<StudioEditorPage />, { wrapper });
    fireEvent.click((await screen.findAllByRole('button', { name: /^pin/ }))[2]);
    await pick('hints.neverWith tee pants', 'hints.swapIn chinos');
    expect(screen.getByText('pinnedFirst pants')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'previous rows.top' }));
    fireEvent.click(screen.getByRole('button', { name: 'next rows.top' }));
    await bubble('hints.neverWith tee pants');
    expect(screen.queryByText('pinnedFirst pants')).toBeNull();
  });

  it('speaks the first hint in a region that was there before it', async () => {
    let answer = (_hints: Answer) => {};
    state.outfit = { ...state.outfit, items: [TEE, PANTS] };
    state.answer = () => new Promise((resolve) => { answer = resolve; });
    render(<StudioEditorPage />, { wrapper });
    await waitFor(() => expect(state.asked).toHaveLength(1), HANG);
    const before = screen.getAllByRole('status');
    await act(async () => answer(never('tee', 'pants')));
    await bubble('hints.neverWith tee pants');
    expect(before.map((region) => region.isConnected && region.textContent)).toContain('hints.neverWith tee pants');
  });

  it('cuts long names in the lines about a pin and Undo, and says them whole', async () => {
    const long = 'Grandfather’s hand-stitched navy silk tie from Como';
    const chinos = { ...piece('chinos', 'chinos'), name: `${long} 2` };
    state.outfit = { ...state.outfit, items: [TEE, { ...PANTS, name: long }] };
    state.answer = async (pieces) => (pieces.includes('pants') ? wearWith('tee', chinos) : never('tee', 'chinos', piece('jeans', 'jeans')));
    render(<StudioEditorPage />, { wrapper });
    await pick(`hints.wearWith tee ${long} 2`, `addPiece ${long} 2`);
    expect(screen.getByText('replaced Grandfather’s…')).toHaveAttribute('aria-hidden', 'true');
    expect(screen.getByText(`replaced ${long}`)).toHaveClass('sr-only');
    fireEvent.click(screen.getAllByRole('button', { name: /^pin/ })[2]);
    await pick(`hints.neverWith tee ${long} 2`, 'hints.swapIn jeans');
    expect(screen.getByText('pinnedFirst Grandfather’s…')).toHaveAttribute('aria-hidden', 'true');
    expect(screen.getByText(`pinnedFirst ${long} 2`)).toHaveClass('sr-only');
  });

  it('names the piece that asks when there are several to choose from, or none', async () => {
    state.answer = async () => wearWith('tee', TIE, piece('bow', 'tie'));
    render(<StudioEditorPage />, { wrapper });
    await bubble('hints.wearWithAny tee');
    cleanup();
    pageClient.current = createQueryClient();
    state.answer = async () => wearWith('tee');
    render(<StudioEditorPage />, { wrapper });
    const shown = await bubble('hints.wearWithNone tee');
    expect(within(shown).getAllByRole('button')).toHaveLength(1);
  });

  it.each([
    ['Grandfather’s hand-stitched navy silk tie from Como', 'Grandfather’s…'],
    ['日本製の手縫いシルクネクタイ', '日本製の手縫いシル…'],
  ])('cuts long names short on screen and says them whole to a screen reader', async (long, cut) => {
    state.outfit = { ...state.outfit, items: [{ ...TEE, name: long }, PANTS] };
    state.answer = async () => wearWith('tee', { ...TIE, name: `${long} 2` });
    render(<StudioEditorPage />, { wrapper });
    const shown = await bubble(`hints.wearWith ${long} ${long} 2`);
    expect(within(shown).getByRole('button', { name: `hints.wearWith ${long} ${long} 2` })).toHaveTextContent(`hints.wearWith ${cut} ${cut}`);
  });
});

describe('wearing a piece that a rule asks for', () => {
  const load = (...items: BuildPiece[]) => boardReducer(EMPTY_BOARD, { type: 'LOAD', items, name: '', occasion: null });
  const wear = (board: ReturnType<typeof load>, wanted: BuildPiece, askedBy: string) => boardReducer(board, { type: 'WEAR', piece: wanted, askedBy });
  const ids = (board: ReturnType<typeof load>) => board.studio.items.map((item) => item.id).sort();
  const underwear = (id: string) => piece(id, 'underwear');

  it.each([
    ['a tie in place of a tie', [TEE, piece('red', 'tie')], TIE, 'tee', ['tee', 'tie']],
    ['a hat in place of a hat, beside a belt', [TEE, BELT, piece('cap', 'hat')], piece('straw', 'hat'), 'tee', ['belt', 'straw', 'tee']],
    ['panties beside the bra that asks', [TEE, underwear('bra')], underwear('panties'), 'bra', ['bra', 'panties', 'tee']],
    ['jewelry beside other jewelry', [TEE, piece('ring', 'accessories')], piece('chain', 'accessories'), 'tee', ['chain', 'ring', 'tee']],
    ['shoes in place of shoes', [TEE, piece('old', 'shoes')], piece('new', 'shoes'), 'tee', ['new', 'tee']],
    ['a polo over the tee that asks', [TEE, PANTS], piece('polo', 'polo'), 'tee', ['pants', 'polo', 'tee']],
    ['a dress over the tights that ask', [TEE, piece('tights', 'tights')], piece('dress', 'dress'), 'tights', ['dress', 'tights']],
  ])('puts on %s', (_what, worn, wanted, askedBy, left) => {
    const board = wear(load(...worn), wanted, askedBy);
    expect(ids(board)).toEqual(left);
    expect(board.touched).toBe(true);
  });

  it('does not keep the piece that asks to put back later', () => {
    const board = wear(load(TEE, PANTS), piece('dress', 'dress'), 'pants');
    expect(ids(board)).toContain('pants');
    expect(board.stash).toBeNull();
  });

  it('swaps a piece in its row, but not a pinned one', () => {
    const chinos = piece('chinos', 'chinos');
    const board = load(TEE, PANTS);
    const swapped = boardReducer(board, { type: 'SWAP', out: 'pants', piece: chinos });
    expect([ids(swapped), swapped.held]).toEqual([['chinos', 'tee'], { top: 'tee', bottom: 'chinos' }]);
    const pinned = boardReducer(board, { type: 'PIN', row: 'bottom' });
    expect(boardReducer(pinned, { type: 'SWAP', out: 'pants', piece: chinos })).toBe(pinned);
  });
});

it('puts the new pair where the old one was and leaves rows, pins and other pieces alone', () => {
  const loaded = boardReducer(EMPTY_BOARD, {
    type: 'LOAD', items: [TEE, LOW, PANTS, piece('spare', 'socks')], name: '', occasion: null, pins: ['bottom'], held: { bottom: 'pants' },
  });
  const swapped = boardReducer(loaded, { type: 'SWAP', out: 'low', piece: CREW });
  expect(swapped.studio.items.map((item) => item.id)).toEqual(['tee', 'pants', 'crew', 'spare']);
  expect([swapped.held, swapped.pins, swapped.touched]).toEqual([loaded.held, ['bottom'], true]);
  expect(boardReducer(swapped, { type: 'SWAP', out: 'low', piece: KNEE })).toBe(swapped);
  expect(boardReducer(swapped, { type: 'SWAP', out: 'crew', piece: piece('spare', 'socks') })).toBe(swapped);
});
