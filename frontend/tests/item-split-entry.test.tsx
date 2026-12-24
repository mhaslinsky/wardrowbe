import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { NextIntlClientProvider } from 'next-intl';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ItemDetailDialog } from '@/components/item-detail-dialog';
import { api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import type { Item } from '@/lib/types';
import { emptyApiGet } from './api-mocks';
import { itemAction, openItemMenu } from './item-menu';

vi.unmock('next-intl');
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  setAccessToken: vi.fn(),
}));
vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}));

function catalog(namespace: string) {
  return JSON.parse(readFileSync(resolve(__dirname, '..', 'messages', 'en', `${namespace}.json`), 'utf8'));
}
const wardrobe = catalog('wardrobe');
const SPLIT_TITLE = wardrobe.itemDetail.titles.splitPhoto;

const item = {
  id: 'i1',
  type: 'shirt',
  status: 'ready',
  processing_kind: null,
  is_archived: false,
  tags: { colors: ['navy'], style: [], season: [] },
  images: [],
  image_url: '/api/v1/images/u1/photo.jpg',
  wear_count: 0,
  wears_since_wash: 0,
  effective_wash_interval: 3,
} as unknown as Item;

function renderDialog(props: Partial<Item> = {}) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  client.setQueryData(queryKeys.features, {
    background_removal: true,
    max_upload_size_mb: 20,
    ai_ui_enabled: true,
  });
  const messages = Object.fromEntries(['wardrobe', 'constants', 'common', 'errors'].map((ns) => [ns, catalog(ns)]));
  const dialog = (next: Partial<Item>) => (
    <QueryClientProvider client={client}>
      <NextIntlClientProvider locale="en" messages={messages} onError={() => {}}>
        <ItemDetailDialog item={{ ...item, ...next } as Item} open onOpenChange={() => {}} />
      </NextIntlClientProvider>
    </QueryClientProvider>
  );
  const view = render(dialog(props));
  return { rerender: (next: Partial<Item>) => view.rerender(dialog(next)) };
}

beforeEach(() => {
  vi.mocked(api.get).mockReset();
  vi.mocked(api.get).mockImplementation(emptyApiGet);
  vi.mocked(api.post).mockReset();
  vi.mocked(api.post).mockReturnValue(new Promise(() => {}));
});

describe('the item dialog header', () => {
  it('shows only favorite, edit, menu and close, and names every other action in the menu', () => {
    renderDialog({ name: 'A long name that never pushes a button away', original_image_path: 'u1/before.jpg' } as Partial<Item>);
    const { titles, actions } = wardrobe.itemDetail;
    const header = screen.getByRole('heading', { name: /A long name/ }).parentElement!;

    expect(within(header).getAllByRole('button').map((button) => button.title)).toEqual([
      titles.toggleFavorite, actions.editItem, titles.moreActions, 'Close',
    ]);
    expect(within(openItemMenu()).getAllByRole('menuitem').map((entry) => entry.textContent)).toEqual(expect.arrayContaining([
      titles.suggestOutfit, titles.replaceImage, titles.rotateLeft, titles.rotateRight, titles.removeBackground,
      titles.undoBackgroundRemoval, titles.splitPhoto, titles.reanalyzeWithAI, titles.reanalyzeAndReplace,
    ]));
  });
});

describe('Split photo entry point in the item dialog', () => {
  it('is hidden for an archived item', () => {
    renderDialog({ is_archived: true, status: 'archived' } as Partial<Item>);

    openItemMenu();
    expect(screen.queryByRole('menuitem', { name: SPLIT_TITLE })).not.toBeInTheDocument();
  });

  it.each(['rotate', 'background_removal'] as const)('is disabled while a %s job runs', (kind) => {
    renderDialog({ status: 'processing', processing_kind: kind });

    expect(itemAction(SPLIT_TITLE)).toHaveAttribute('aria-disabled', 'true');
  });

  it('opens the split dialog, and closes it when another item is shown', () => {
    const { rerender } = renderDialog();

    fireEvent.click(itemAction(SPLIT_TITLE));
    expect(screen.getByText(wardrobe.splitPhoto.description)).toBeInTheDocument();

    rerender({ id: 'i2' });

    expect(screen.queryByText(wardrobe.splitPhoto.description)).not.toBeInTheDocument();
  });
});
