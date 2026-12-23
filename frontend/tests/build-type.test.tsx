import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import StudioEditorPage from '@/app/dashboard/outfits/new/page';
import { boardReducer, EMPTY_BOARD, type BoardAction } from '@/components/look/build/board';
import type { BuildPiece } from '@/components/look/build/pieces';
import { ApiError } from '@/lib/api';

type Piece = { id: string; type: string; name: string };

const state = vi.hoisted(() => ({
  create: vi.fn(),
  asked: [] as string[],
  answered: [] as string[],
  wait: {} as Record<string, Promise<void>>,
  wardrobe: {} as Record<string, { id: string; type: string; name: string }[]>,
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
    get: async (url: string, options?: { params: Record<string, string> }) => {
      const all = Object.values(state.wardrobe).flat();
      if (url !== '/items') {
        const found = all.find((item) => item.id === url.split('/').pop());
        if (!found) throw new ApiError('gone', 404, {});
        return found;
      }
      const { search, group, type, page, page_size: size } = options!.params;
      if (search) state.asked.push(search);
      await state.wait[search];
      const items = (group ? state.wardrobe[group] ?? [] : all)
        .filter((item) => (!type || item.type === type) && (!search || item.name.toLowerCase().includes(search)));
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
vi.mock('@/lib/hooks/use-translated-constants', () => ({ useTypeLabel: () => (value: string) => value }));
vi.mock('@/components/shared/occasion-chips', () => ({
  OccasionChips: ({ onSelect }: { onSelect: (value: string) => void }) => (
    <button type="button" onClick={() => onSelect('casual')}>casual</button>
  ),
}));
vi.mock('@/components/shared/clone-to-lookbook-dialog', () => ({ CloneToLookbookDialog: () => null }));

beforeEach(() => {
  window.localStorage.clear();
  state.create.mockReset().mockResolvedValue({ id: 'saved' });
  state.asked = [];
  state.answered = [];
  state.wait = {};
  state.wardrobe = {
    layers: [{ id: 'jacket', type: 'jacket', name: 'Jacket' }, { id: 'coat', type: 'coat', name: 'Coat' }],
    tops: [{ id: 'tee', type: 't-shirt', name: 'Tee' }, { id: 'polo', type: 'polo', name: 'Polo' }],
    bottoms: [{ id: 'jeans', type: 'jeans', name: 'Jeans' }],
    shoes: [{ id: 'boots', type: 'boots', name: 'Boots' }],
    extras: [{ id: 'belt', type: 'belt', name: 'Belt' }],
  };
});
afterEach(cleanup);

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
const stored = () => JSON.parse(window.localStorage.getItem('studio_draft_v1')!);

async function openTyping(before?: () => void) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <StudioEditorPage />
    </QueryClientProvider>
  );
  // Every row takes its first piece before anything is typed.
  await waitFor(() => expect(Array.from(document.querySelectorAll('[aria-current="true"]'), (slide) => slide.textContent))
    .toEqual(['Jacket', 'Tee', 'Jeans', 'Boots']));
  before?.();
  fireEvent.click(screen.getByRole('button', { name: 'typeAPiece' }));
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
  expect(inTray()).toEqual(['Jacket', 'Tee', 'Jeans', 'Boots']);
});

describe('adding a typed piece', () => {
  const piece = (id: string, kind: string): BuildPiece => ({ id, type: kind, name: id });
  const run = (...actions: BoardAction[]) => actions.reduce(boardReducer, EMPTY_BOARD);
  const add = (id: string, kind: string): BoardAction => ({ type: 'ADD', piece: piece(id, kind) });
  const ids = (board: ReturnType<typeof run>) => board.studio.items.map((item) => item.id).sort();

  it('never takes off a piece that is already in the outfit', () => {
    expect(ids(run(add('tee', 't-shirt'), add('tee', 't-shirt')))).toEqual(['tee']);
  });

  it('keeps one belt', () => {
    expect(ids(run(add('brown', 'belt'), add('black', 'belt')))).toEqual(['black']);
  });
});
