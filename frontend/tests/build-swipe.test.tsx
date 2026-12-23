import { readFileSync } from 'node:fs';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import StudioEditorPage from '@/app/dashboard/outfits/new/page';
import { rowOfType, type Row } from '@/components/look/build/pieces';

const state = vi.hoisted(() => ({
  create: vi.fn(),
  wardrobe: {} as Record<string, { id: string; type: string; name: string; needs_wash?: boolean; is_archived?: boolean }[]>,
  single: {} as Record<string, { id: string; type: string; name: string }>,
}));

vi.mock('next/image', () => ({ default: ({ fill, ...props }: any) => <img {...props} /> }));
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock('@/lib/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/lib/api')>(),
  api: {
    get: async (url: string, options?: { params: Record<string, string> }) => {
      if (url !== '/items') return state.single[url.split('/').pop()!];
      const items = state.wardrobe[options!.params.group] ?? [];
      const page = Number(options!.params.page), size = Number(options!.params.page_size);
      return { items: items.slice((page - 1) * size, page * size), page, has_more: page * size < items.length, total: items.length, page_size: size };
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
vi.mock('@/lib/hooks/use-translated-constants', () => ({
  useTypeLabel: () => (value: string) => value,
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
  state.create.mockReset().mockResolvedValue({ id: 'saved' });
  state.single = {};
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
  expect(JSON.parse(window.localStorage.getItem('studio_draft_v1')!).items).not.toContain('jeans');
  swipeTo('top', 'Tee');
  await waitFor(() => expect(shown('bottom')).toBe('Jeans'));
});

it('keeps one-pieces out of the top row while the bottom is pinned', async () => {
  open();
  await ready();
  fireEvent.click(within(lane('bottom')).getByRole('button', { name: 'pin' }));
  expect(within(lane('top')).queryByRole('img', { name: 'Dress' })).toBeNull();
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
  window.localStorage.setItem('studio_draft_v1', JSON.stringify({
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

it('says the name is required only while it is', async () => {
  open();
  await ready();
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  const sheet = await screen.findByRole('dialog');
  expect(within(sheet).getByText('nameRequired', { selector: 'span' })).toBeInTheDocument();
  fireEvent.click(within(sheet).getByRole('checkbox'));
  expect(within(sheet).queryByText('nameRequired', { selector: 'span' })).toBeNull();
});

describe('row of a type', () => {
  it('agrees with the groups the items route filters by', () => {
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
