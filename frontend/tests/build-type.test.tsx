import { sessionMock } from './setup';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import StudioEditorPage from '@/app/dashboard/outfits/new/page';
import { boardReducer, EMPTY_BOARD, type BoardAction } from '@/components/look/build/board';
import type { BuildPiece } from '@/components/look/build/pieces';
import { ApiError } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';

type Piece = { id: string; type: string; name: string; subtype?: string };

const state = vi.hoisted(() => ({
  create: vi.fn(),
  asked: [] as string[],
  answered: [] as string[],
  wait: {} as Record<string, Promise<void>>,
  wardrobe: {} as Record<string, { id: string; type: string; name: string; subtype?: string; is_archived?: boolean }[]>,
  broken: '',
}));

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn(), info: vi.fn() } }));
vi.mock('next/image', () => ({ default: ({ fill, ...props }: any) => <img {...props} /> }));
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock('@/lib/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/lib/api')>(),
  api: {
    post: async () => ({ items: state.wardrobe.extras }),
    get: async (url: string, options?: { params: Record<string, string> }) => {
      const all = Object.values(state.wardrobe).flat();
      if (url !== '/items') {
        const id = url.split('/').pop();
        state.asked.push(`item:${id}`);
        if (state.broken === `item:${id}`) throw new ApiError('down', 500, {});
        const found = all.find((item) => item.id === id);
        await state.wait[`item:${found?.id}`];
        if (!found) throw new ApiError('gone', 404, {});
        // A copy, as a server's answer is, so that the cache is not edited behind its back.
        return { ...found };
      }
      const { search, group, type, watches, page, page_size: size } = options!.params;
      if (search) state.asked.push(search);
      await state.wait[search ?? group];
      if (search && search === state.broken) throw new ApiError('down', 500, {});
      const items = (group ? state.wardrobe[group] ?? [] : all)
        .filter((item) => (!type || item.type === type) && (!watches || item.type === 'watch' || (item.type === 'accessories' && !!(item as Piece).subtype?.toLowerCase().startsWith('watch'))) && (!search || item.name.toLowerCase().includes(search)));
      if (search) state.answered.push(search);
      return { items, page: Number(page), has_more: false, total: items.length, page_size: Number(size) };
    },
  },
}));
vi.mock('@/lib/hooks/use-outfits', () => ({
  useOutfit: () => ({ data: undefined, isLoading: false, isError: false, error: null, refetch: vi.fn() }),
}));
vi.mock('@/lib/hooks/use-studio', () => ({
  useCreateStudioOutfit: () => ({ mutateAsync: state.create, isPending: false }),
  usePatchOutfit: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));
vi.mock('@/lib/hooks/use-user', () => ({ useUserToday: () => () => '2026-12-23' }));
vi.mock('@/lib/hooks/use-translated-constants', () => ({ useTypeLabel: () => (value: string) => value, useSubtypeLabel: () => (value: string) => value, useColorLabel: () => (value: string) => value }));
vi.mock('@/components/shared/occasion-chips', () => ({
  OccasionChips: ({ onSelect }: { onSelect: (value: string) => void }) => (
    <button type="button" onClick={() => onSelect('casual')}>casual</button>
  ),
}));
vi.mock('@/components/shared/clone-to-lookbook-dialog', () => ({ CloneToLookbookDialog: () => null }));

beforeEach(() => {
  window.localStorage.clear();
  Object.assign(sessionMock, { status: 'authenticated', data: { user: { id: 'me' }, expires: '' } });
  state.create.mockReset().mockResolvedValue({ id: 'saved' });
  state.asked = [];
  state.answered = [];
  state.wait = {};
  state.broken = '';
  state.wardrobe = {
    layers: [{ id: 'jacket', type: 'jacket', name: 'Jacket' }, { id: 'coat', type: 'coat', name: 'Coat' }],
    tops: [{ id: 'tee', type: 't-shirt', name: 'Tee' }, { id: 'polo', type: 'polo', name: 'Polo' }],
    bottoms: [{ id: 'jeans', type: 'jeans', name: 'Jeans' }],
    shoes: [{ id: 'boots', type: 'boots', name: 'Boots' }],
    extras: [{ id: 'belt', type: 'belt', name: 'Belt' }],
  };
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const box = () => screen.getByRole('textbox', { name: 'typeAPiece' });
const tray = () => screen.getByRole('list', { name: 'tray' });
const inTray = () => Array.from(tray().querySelectorAll('button[aria-label="remove"]'), (button) => button.textContent);
const next = () => tray().querySelector('[aria-current="true"]')?.textContent;
const type = (words: string) => fireEvent.change(box(), { target: { value: words } });
const enter = () => fireEvent.submit(box().closest('form')!);
const match = async (name: string) => (await screen.findAllByText(name))
  .map((found) => found.closest('button[aria-label="addPiece"]'))
  .find(Boolean) as HTMLElement;
const tap = async (name: string) => {
  const button = await match(name);
  fireEvent.click(button);
};
const stored = () => JSON.parse(window.localStorage.getItem('studio_draft_v2:me')!);

async function openTyping(before?: () => void, staleTime = 0) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime } } });
  render(
    <QueryClientProvider client={client}>
      <nav>places</nav>
      <StudioEditorPage />
    </QueryClientProvider>
  );
  // Every row takes its first piece before anything is typed.
  await waitFor(() => expect(Array.from(document.querySelectorAll('[aria-current="true"]'), (slide) => slide.textContent))
    .toEqual(['Jacket', 'Tee', 'Jeans', 'Boots']));
  before?.();
  fireEvent.click(screen.getByRole('button', { name: 'typeAPiece' }));
  return client;
}

/** Holds back the answers asked under this key until released. */
function gate(key: string) {
  let release = () => {};
  state.wait[key] = new Promise<void>((resolve) => { release = resolve; });
  return async () => {
    await act(async () => release());
    await act(async () => {});
  };
}
const gap = (name: string) => within(tray()).getByRole('button', { name });
const offered = (name: string) => screen.queryAllByText(name).some((found) => found.closest('button[aria-label="addPiece"]'));
const archive = (id: string) => {
  for (const item of Object.values(state.wardrobe).flat()) if (item.id === id) item.is_archived = true;
};
const cached = (id: string, type: string, name: string) => ({ id, type, name, is_archived: true });
function screenHeight(height: number) {
  vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener: () => {}, removeEventListener: () => {} }));
  vi.stubGlobal('visualViewport', { height, offsetTop: 0, addEventListener: () => {}, removeEventListener: () => {} });
}

function empty() {
  for (const button of within(tray()).getAllByRole('button', { name: 'remove' })) fireEvent.click(button);
}

async function save() {
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  const sheet = await screen.findByRole('dialog');
  fireEvent.change(within(sheet).getByLabelText(/^name/), { target: { value: 'Friday' } });
  fireEvent.click(within(sheet).getByRole('button', { name: 'casual' }));
  fireEvent.click(within(sheet).getByRole('button', { name: 'save' }));
  await waitFor(() => expect(state.create).toHaveBeenCalled());
  return state.create.mock.calls[0][0].items.sort();
}

it('builds a whole outfit by typing, moving on to the next missing kind', async () => {
  await openTyping();
  expect(box()).toHaveFocus();
  empty();
  for (const [kind, word, name] of [['rows.layer', 'coat', 'Coat'], ['rows.top', 'polo', 'Polo'], ['rows.bottom', 'jea', 'Jeans'], ['rows.shoes', 'boo', 'Boots']]) {
    expect(next()).toBe(kind);
    type(word);
    await waitFor(() => expect(state.answered).toContain(word));
    await tap(name);
    expect(box()).toHaveValue('');
  }
  expect(await save()).toEqual(['boots', 'coat', 'jeans', 'polo']);
});

it('takes the first match on Enter, even before it has answered', async () => {
  await openTyping();
  empty();
  type('coat');
  enter();
  await waitFor(() => expect(inTray()).toEqual(['Coat']));
});

it('does nothing on Enter with no match, and says there is none', async () => {
  await openTyping();
  const before = inTray();
  type('zebra');
  enter();
  await screen.findByText('noMatch');
  enter();
  expect(inTray()).toEqual(before);
});

it('drops an answer that arrives after a newer question', async () => {
  let release = () => {};
  state.wait.coat = new Promise<void>((resolve) => { release = resolve; });
  await openTyping();
  empty();
  type('coat');
  await waitFor(() => expect(state.asked).toContain('coat'));
  type('polo');
  await match('Polo');
  await act(async () => release());
  await waitFor(() => expect(state.answered).toContain('coat'));
  await act(async () => {});
  expect(screen.queryByText('Coat')).toBeNull();
  enter();
  expect(inTray()).toEqual(['Polo']);
});

it('keeps every piece and pin when switching both ways', async () => {
  await openTyping(() => {
    const top = document.querySelector('[data-row="top"]') as HTMLElement;
    fireEvent.click(within(top).getByRole('button', { name: 'pin' }));
  });
  expect(inTray()).toEqual(['Jacket', 'Tee', 'Jeans', 'Boots']);
  fireEvent.click(within(tray()).getByText('Boots').closest('button')!);
  fireEvent.click(screen.getByRole('button', { name: 'swipeInstead' }));
  const lane = (row: string) => document.querySelector(`[data-row="${row}"]`) as HTMLElement;
  expect(within(lane('top')).getByRole('button', { name: 'unpin' })).toBeInTheDocument();
  await waitFor(() => expect(lane('shoes').textContent).toContain('Boots'));
  expect(stored().items.sort()).toEqual(['jacket', 'jeans', 'tee']);
  fireEvent.click(screen.getByRole('button', { name: 'typeAPiece' }));
  expect(inTray()).toEqual(['Jacket', 'Tee', 'Jeans']);
  expect(stored().pins).toEqual(['top']);
});

it('replaces a filled kind, names the piece it took out, and puts it back on Undo', async () => {
  await openTyping();
  type('polo');
  await waitFor(() => expect(state.answered).toContain('polo'));
  await tap('Polo');
  expect(inTray()).toEqual(['Jacket', 'Polo', 'Jeans', 'Boots']);
  expect(screen.getByText('replaced')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'undo' }));
  expect(inTray()).toEqual(['Jacket', 'Tee', 'Jeans', 'Boots']);
  expect(screen.queryByText('replaced')).toBeNull();
});

it('leaves a pinned piece in place and says to unpin it', async () => {
  await openTyping(() => {
    const top = document.querySelector('[data-row="top"]') as HTMLElement;
    fireEvent.click(within(top).getByRole('button', { name: 'pin' }));
  });
  type('polo');
  await waitFor(() => expect(state.answered).toContain('polo'));
  await tap('Polo');
  expect(screen.getByText('pinnedFirst')).toBeInTheDocument();
  expect(box()).toHaveValue('polo');
  expect(inTray()).toEqual(['Jacket', 'Tee', 'Jeans', 'Boots']);
});

it.each([
  ['Save is opened', async () => { fireEvent.click(screen.getByRole('button', { name: 'save' })); }],
  ['another kind is tapped', async () => { fireEvent.click(gap('rows.shoes')); }],
  ['more is typed', async () => { type('coa'); type('coat'); }],
  ['a space is typed at the end', async () => { type('coat '); }],
])('forgets a waiting Enter when %s', async (_, happens) => {
  await openTyping();
  empty();
  // The belt keeps Save usable with an otherwise empty outfit.
  type('belt');
  await tap('Belt');
  const list = tray();
  const release = gate('coat');
  type('coat');
  enter();
  await waitFor(() => expect(state.asked).toContain('coat'));
  await happens();
  await release();
  await waitFor(() => expect(state.answered).toContain('coat'));
  await act(async () => {});
  expect(list.textContent).not.toContain('Coat');
});

it('forgets a waiting Enter when the read fails', async () => {
  await openTyping();
  empty();
  state.broken = 'coat';
  type('coat');
  enter();
  const again = await screen.findByRole('button', { name: 'rowError' });
  state.broken = '';
  fireEvent.click(again);
  await match('Coat');
  await act(async () => {});
  expect(inTray()).toEqual([]);
});

it('forgets a waiting Enter when a tap is refused', async () => {
  await openTyping(() => {
    const top = document.querySelector('[data-row="top"]') as HTMLElement;
    fireEvent.click(within(top).getByRole('button', { name: 'pin' }));
  });
  type('o');
  const polo = await match('Polo');
  const release = gate('coat');
  type('coat');
  enter();
  await waitFor(() => expect(state.asked).toContain('coat'));
  fireEvent.click(polo);
  await release();
  await match('Coat');
  await act(async () => {});
  expect(inTray()).toEqual(['Jacket', 'Tee', 'Jeans', 'Boots']);
});

it('does not take the old first match when Enter follows new words', async () => {
  await openTyping();
  empty();
  type('co');
  await match('Coat');
  const release = gate('polo');
  type('polo');
  enter();
  expect(inTray()).toEqual([]);
  await release();
  await waitFor(() => expect(inTray()).toEqual(['Polo']));
});

it('keeps the line about the last tap outside the scrolling matches, which start at the top again', async () => {
  await openTyping();
  type('polo');
  await waitFor(() => expect(state.answered).toContain('polo'));
  const button = await match('Polo');
  const scroller = button.closest('[data-matches]') as HTMLElement;
  scroller.scrollTop = 200;
  fireEvent.click(button);
  expect(scroller.scrollTop).toBe(0);
  expect(scroller).not.toContainElement(screen.getByText('replaced'));
});

it('shows nothing of the last kind under the name of the next one', async () => {
  await openTyping();
  empty();
  await match('Jacket');
  const release = gate('shoes');
  fireEvent.click(gap('rows.shoes'));
  expect(offered('Jacket')).toBe(false);
  await release();
  await match('Boots');
});

it('puts what it covers out of reach until it is left', async () => {
  screenHeight(600);
  await openTyping();
  expect(screen.getByText('places')).toHaveAttribute('inert');
  fireEvent.click(screen.getByRole('button', { name: 'swipeInstead' }));
  expect(screen.getByText('places')).not.toHaveAttribute('inert');
});

it('gives the matches the room of the title and tray on a very low screen', async () => {
  screenHeight(200);
  render(<QueryClientProvider client={new QueryClient()}><StudioEditorPage /></QueryClientProvider>);
  fireEvent.click(await screen.findByRole('button', { name: 'typeAPiece' }));
  expect(screen.queryByRole('list', { name: 'tray' })).toBeNull();
  expect(screen.queryByRole('heading', { name: 'title' })).toBeNull();
  expect(box()).toBeInTheDocument();
});

it('says in the open save sheet that a piece is gone', async () => {
  const client = await openTyping();
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  const sheet = await screen.findByRole('dialog');
  archive('tee');
  const release = gate('item:tee');
  await act(async () => { void client.invalidateQueries({ queryKey: queryKeys.item('tee') }); });
  await release();
  await waitFor(() => expect(within(sheet).getByText('gone')).toBeInTheDocument());
});

it('cannot be saved while a piece that looks gone is being asked for again', async () => {
  const client = await openTyping();
  const release = gate('item:tee');
  act(() => { client.setQueryData(queryKeys.item('tee'), cached('tee', 't-shirt', 'Tee')); });
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  const sheet = await screen.findByRole('dialog');
  fireEvent.change(within(sheet).getByLabelText(/^name/), { target: { value: 'Friday' } });
  fireEvent.click(within(sheet).getByRole('button', { name: 'casual' }));
  const button = within(sheet).getByRole('button', { name: 'save' });
  expect(button).toBeDisabled();
  await release();
  await waitFor(() => expect(button).toBeEnabled());
});

it('keeps a restored piece that the cache still calls archived', async () => {
  const client = await openTyping();
  act(() => { client.setQueryData(queryKeys.item('tee'), cached('tee', 't-shirt', 'Tee')); });
  await waitFor(() => expect(client.getQueryData(queryKeys.item('tee'))).not.toHaveProperty('is_archived', true));
  await act(async () => {});
  expect(inTray()).toContain('Tee');
  expect(screen.queryByText('gone')).toBeNull();
});

it('never adds a piece known to be archived', async () => {
  const client = await openTyping();
  archive('polo');
  client.setQueryData(queryKeys.item('polo'), cached('polo', 'polo', 'Polo'));
  type('polo');
  await waitFor(() => expect(state.answered).toContain('polo'));
  await tap('Polo');
  expect(inTray()).not.toContain('Polo');
  expect(box()).toHaveValue('polo');
  expect(await screen.findByText('gone')).toBeInTheDocument();
});

it('never covers a dialog that was open when the screen got narrow', async () => {
  let narrow = () => {};
  const query = { matches: false, addEventListener: (_: string, read: () => void) => {
    narrow = () => { query.matches = true; read(); };
  }, removeEventListener: () => {} };
  vi.stubGlobal('matchMedia', () => query);
  await openTyping();
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  const sheet = await screen.findByRole('dialog');
  act(() => narrow());
  expect(sheet.closest('[inert]')).toBeNull();
});

async function fillSheet() {
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  const sheet = await screen.findByRole('dialog');
  fireEvent.change(within(sheet).getByLabelText(/^name/), { target: { value: 'Friday' } });
  fireEvent.click(within(sheet).getByRole('button', { name: 'casual' }));
  return within(sheet).getByRole('button', { name: 'save' });
}
const reads = () => state.asked.filter((key) => key === 'item:tee').length;
/** Puts a stale "archived" answer in the cache and waits until the piece is being asked about. */
async function looksArchived(client: QueryClient) {
  const before = reads();
  act(() => { client.setQueryData(queryKeys.item('tee'), cached('tee', 't-shirt', 'Tee')); });
  await waitFor(() => expect(reads()).toBeGreaterThan(before));
}

it('asks again about a piece that comes back', async () => {
  const client = await openTyping(undefined, Infinity);
  state.broken = 'item:tee';
  await looksArchived(client);
  await screen.findByText('unchecked');
  type('polo');
  await waitFor(() => expect(state.answered).toContain('polo'));
  await tap('Polo');
  state.broken = '';
  archive('tee');
  fireEvent.click(screen.getByRole('button', { name: 'undo' }));
  await screen.findByText('gone');
  expect(inTray()).not.toContain('Tee');
});

it('frees Save when the piece being checked is taken out', async () => {
  const client = await openTyping();
  gate('item:tee');
  await looksArchived(client);
  fireEvent.click(within(tray()).getByText('Tee').closest('button')!);
  expect(await fillSheet()).toBeEnabled();
});

it('frees Save after starting over while a piece is being checked', async () => {
  const client = await openTyping();
  gate('item:tee');
  await looksArchived(client);
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  fireEvent.click(await screen.findByRole('button', { name: 'draft.startFresh' }));
  type('belt');
  await tap('Belt');
  expect(await fillSheet()).toBeEnabled();
});

it('says a piece could not be checked and lets it be saved', async () => {
  const client = await openTyping();
  state.broken = 'item:tee';
  await looksArchived(client);
  const button = await fillSheet();
  await waitFor(() => expect(button).toBeEnabled());
  expect(within(screen.getByRole('dialog')).getByText('unchecked')).toBeInTheDocument();
});

const bands = () => {
  state.wardrobe.extras.push(
    { id: 'strap', type: 'accessories', subtype: 'watch-strap', name: 'Strap' },
    { id: 'band', type: 'accessories', subtype: 'Watch Strap', name: 'Band' },
    { id: 'diver', type: 'watch', name: 'Diver' },
    { id: 'ring', type: 'accessories', subtype: 'ring', name: 'Ring' },
  );
};
const addBand = () => screen.queryByRole('button', { name: 'add.watch' });

it('offers the watch bands, drops the button once one is on, and swaps it for the next', async () => {
  bands();
  render(<QueryClientProvider client={new QueryClient()}><StudioEditorPage /></QueryClientProvider>);
  fireEvent.click(await screen.findByRole('button', { name: 'add.watch' }));
  expect(await match('Strap')).toBeInTheDocument();
  expect(offered('Band')).toBe(true);
  expect(offered('Diver')).toBe(true);
  expect(offered('Ring')).toBe(false);
  await tap('Strap');
  expect(addBand()).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'typeAPiece' }));
  type('band');
  await waitFor(() => expect(state.answered).toContain('band'));
  await tap('Band');
  expect(inTray()).toContain('Band');
  expect(inTray()).not.toContain('Strap');
  fireEvent.click(gap('extras'));
  type('diver');
  await waitFor(() => expect(state.answered).toContain('diver'));
  await tap('Diver');
  expect(inTray()).toContain('Diver');
  expect(inTray()).not.toContain('Band');
  fireEvent.click(screen.getByRole('button', { name: 'swipeInstead' }));
  expect(addBand()).toBeNull();
});

it('goes back to the rows after one pick from a button below them, on Enter too', async () => {
  bands();
  render(<QueryClientProvider client={new QueryClient()}><StudioEditorPage /></QueryClientProvider>);
  fireEvent.click(await screen.findByRole('button', { name: 'add.watch' }));
  type('strap');
  await waitFor(() => expect(state.answered).toContain('strap'));
  enter();
  await waitFor(() => expect(screen.queryByRole('textbox', { name: 'typeAPiece' })).toBeNull());
  expect(stored().items).toContain('strap');
});

it('stays on the typing screen when a pick there takes out another piece, so Undo is in reach', async () => {
  bands();
  render(<QueryClientProvider client={new QueryClient()}><StudioEditorPage /></QueryClientProvider>);
  fireEvent.click(await screen.findByRole('button', { name: 'add.watch' }));
  await tap('Strap');
  fireEvent.click(screen.getByRole('button', { name: 'add.belt' }));
  fireEvent.click(gap('extras'));
  type('diver');
  await waitFor(() => expect(state.answered).toContain('diver'));
  await tap('Diver');
  expect(inTray()).toContain('Diver');
  expect(inTray()).not.toContain('Strap');
  expect(screen.getByRole('button', { name: 'undo' })).toBeInTheDocument();
});

it('still knows the band in a draft that was stored before', async () => {
  bands();
  window.localStorage.setItem('studio_draft_v2:me', JSON.stringify({ items: ['strap'], name: '', occasion: null, timestamp: Date.now() }));
  render(<QueryClientProvider client={new QueryClient()}><StudioEditorPage /></QueryClientProvider>);
  await screen.findByRole('button', { name: 'remove' });
  expect(addBand()).toBeNull();
});

it('knows a band the AI added to the outfit', async () => {
  bands();
  state.wardrobe.extras = state.wardrobe.extras.filter((item) => item.id === 'strap');
  await openTyping();
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  const sheet = await screen.findByRole('dialog');
  fireEvent.click(within(sheet).getByRole('button', { name: 'casual' }));
  fireEvent.click(within(sheet).getByRole('button', { name: 'letAiFinish' }));
  await waitFor(() => expect(stored().items).toContain('strap'));
  fireEvent.keyDown(sheet, { key: 'Escape' });
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  fireEvent.click(screen.getByRole('button', { name: 'swipeInstead' }));
  expect(addBand()).toBeNull();
});

describe('adding a typed piece', () => {
  const piece = (id: string, kind: string): BuildPiece => ({ id, type: kind, name: id });
  const run = (...actions: BoardAction[]) => actions.reduce(boardReducer, EMPTY_BOARD);
  const add = (id: string, kind: string): BoardAction => ({ type: 'ADD', piece: piece(id, kind) });
  const ids = (board: ReturnType<typeof run>) => board.studio.items.map((item) => item.id).sort();

  it('never takes off a piece that is already in the outfit', () => {
    expect(ids(run(add('tee', 't-shirt'), add('tee', 't-shirt')))).toEqual(['tee']);
  });

  it('keeps other accessories, and a band loaded without its subtype', () => {
    const accessory = (id: string, subtype?: string): BoardAction => ({ type: 'ADD', piece: { ...piece(id, 'accessories'), subtype } });
    expect(ids(run(accessory('ring', 'ring'), accessory('old'), accessory('strap', 'watch-strap')))).toEqual(['old', 'ring', 'strap']);
  });

  it('keeps one belt', () => {
    expect(ids(run(add('brown', 'belt'), add('black', 'belt')))).toEqual(['black']);
  });
});
