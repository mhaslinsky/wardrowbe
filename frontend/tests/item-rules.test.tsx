import { readdirSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { NextIntlClientProvider } from 'next-intl';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { ItemDetailDialog } from '@/components/item-detail-dialog';
import { ItemRules } from '@/components/item-rules';
import { api, ApiError } from '@/lib/api';
import type { ItemRule } from '@/lib/hooks/use-item-rules';
import { createQueryClient } from '@/lib/query-client';
import type { Item } from '@/lib/types';
import { emptyApiGet } from './api-mocks';

vi.unmock('next-intl');
vi.mock('next/image', () => ({ default: ({ fill, ...props }: any) => <img {...props} /> }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));
vi.mock('@/lib/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/lib/api')>(),
  api: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
  setAccessToken: vi.fn(),
}));

const english = resolve(__dirname, '..', 'messages', 'en');
const messages = Object.fromEntries(readdirSync(english).map((file) => [
  file.replace('.json', ''), JSON.parse(readFileSync(resolve(english, file), 'utf8')),
]));

const closet = [
  ['suit', 'suit', 'Navy suit'], ['tie', 'tie', 'Navy tie'], ['red', 'tie', 'Red tie'], ['belt', 'belt', 'Black belt'],
  ['bra', 'underwear', 'Lace bra'], ['hat', 'hat', 'Straw hat'],
].map(([id, type, name]) => ({ id, type, name, image_url: `/${id}.png`, needs_wash: id === 'bra' }));
const pieceOf = (id: string) => closet.find((piece) => piece.id === id)! as unknown as ItemRule['piece'];
const rule = (id: string, kind: ItemRule['kind'], target: string | null, extra: Partial<ItemRule> = {}): ItemRule => ({
  id, kind, item_id: 'suit', target_type: null, piece: target ? pieceOf(target) : null, piece_archived: target === 'red', theirs: false, ...extra,
});

let rules: ItemRule[] = [];
const refusal = (status: number, error_code: string) => new ApiError('from the server', status, { detail: { error_code, message: 'from the server' } });

beforeEach(() => {
  rules = [];
  vi.mocked(api.get).mockReset().mockImplementation((async (path: string) => {
    if (path === '/items/suit/rules') return rules;
    if (path === '/items/types') return [{ type: 'belt', count: 1 }, { type: 'underwear', count: 1 }];
    if (path === '/items') return { items: closet, total: closet.length, page: 1, page_size: 20, has_more: false };
    return closet.find((piece) => path === `/items/${piece.id}`) ?? emptyApiGet(path);
  }) as typeof api.get);
  vi.mocked(api.post).mockReset().mockImplementation((async (_path: string, body: { kind: ItemRule['kind']; target_item_id?: string; target_type?: string }) => {
    rules = [...rules, rule('new', body.kind, body.target_item_id ?? null, { target_type: body.target_type ?? null })];
    return rules.at(-1);
  }) as typeof api.post);
  vi.mocked(api.delete).mockReset().mockImplementation((async (path: string) => {
    rules = rules.filter((kept) => !path.endsWith(`/${kept.id}`));
  }) as typeof api.delete);
});

const show = (shown = <ItemRules itemId="suit" />) => render(
  <QueryClientProvider client={createQueryClient()}>
    <NextIntlClientProvider locale="en" messages={messages}>{shown}</NextIntlClientProvider>
  </QueryClientProvider>
);
const START = 'Wear with or never with';
const list = (name: string) => screen.findByRole('list', { name });
const rows = (within_: HTMLElement) => within(within_).getAllByRole('listitem').map((row) => row.textContent);
async function openPicker(button = START) {
  fireEvent.click(await screen.findByRole('button', { name: button }));
  const dialog = await screen.findByRole('dialog');
  await within(dialog).findByRole('button', { name: /Black belt/ });
  return dialog;
}

describe('the rules of a piece', () => {
  it('shows only one button without rules', async () => {
    show();
    await screen.findByRole('button', { name: START });
    expect(screen.getAllByRole('button')).toHaveLength(1);
    expect(screen.queryByRole('list')).toBeNull();
  });

  it('lists its own rules and the ones other pieces hold, and says which is which', async () => {
    rules = [
      rule('one', 'with', 'tie'), rule('two', 'with', 'belt'), rule('three', 'with', 'red'),
      rule('four', 'never', null, { target_type: 'hat' }),
      rule('five', 'never', 'belt', { item_id: 'belt', theirs: true }),
      rule('six', 'never', 'bra', { item_id: 'bra', theirs: true, target_type: 'suit' }),
    ];
    show();
    const alternatives = await screen.findByRole('list', { name: 'Any one of these' });
    expect(rows(alternatives)).toEqual(['Navy tie', 'Red tieArchived']);
    expect(vi.mocked(api.get).mock.calls.map(([path]) => path)).toEqual(['/items/suit/rules']);
    expect(rows(await list('Wear with'))).toEqual(['Black belt']);
    expect(rows(await list('Never with'))).toEqual([
      'Hat (any)', 'Black beltSet on that piece', 'Lace braSet on that piece for Suit (any)',
    ]);
  });

  it('is part of the item dialog', async () => {
    const suit = { ...pieceOf('suit'), status: 'ready', tags: {}, created_at: '2026-01-01T00:00:00Z' } as unknown as Item;
    show(<ItemDetailDialog item={suit} open onOpenChange={() => {}} />);
    await screen.findByRole('button', { name: START });
  });

  it('adds a piece in two taps', async () => {
    show();
    const dialog = await openPicker();
    expect(within(dialog).queryByRole('button', { name: /Navy suit/ })).toBeNull();
    // Underwear and pieces in the wash can have a rule too.
    fireEvent.click(within(dialog).getByRole('button', { name: /Lace bra/ }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(api.post).toHaveBeenCalledWith('/items/suit/rules', { kind: 'with', target_item_id: 'bra' });
    expect(rows(await list('Wear with'))).toEqual(['Lace bra']);
    await waitFor(() => expect(screen.getByRole('button', { name: 'Add a rule' })).toHaveFocus());
    const asked = vi.mocked(api.get).mock.calls.filter(([path]) => path === '/items').map(([, options]) => options?.params);
    expect(asked.every((params) => !params?.needs_wash)).toBe(true);
  });

  it('adds a type', async () => {
    show();
    const dialog = await openPicker();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Never with' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Belt' }));
    fireEvent.click(await within(dialog).findByRole('button', { name: 'Belt (any)' }));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/items/suit/rules', { kind: 'never', target_type: 'belt' }));
    expect(rows(await list('Never with'))).toEqual(['Belt (any)']);
  });

  it.each([
    [refusal(409, 'RULE_EXISTS'), 'You already have this rule.'],
    [refusal(409, 'RULE_CONFLICT'), 'Remove the opposite rule first.'],
    [refusal(422, 'RULE_TARGET_NOT_OWNED'), 'Choose a piece you own.'],
    [refusal(422, 'RULE_PIECE_NOT_OWNED'), 'Choose a piece you own.'],
    [new ApiError('down', 500, {}), 'Could not save. Try again.'],
  ])('says why a rule was refused and keeps the choices', async (error, words) => {
    vi.mocked(api.post).mockRejectedValue(error);
    show();
    const dialog = await openPicker();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Never with' }));
    fireEvent.click(within(dialog).getByRole('button', { name: /Black belt/ }));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(words);
    expect(within(dialog).getByRole('button', { name: 'Never with' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Wear with' }));
    expect(within(dialog).queryByRole('alert')).toBeNull();
  });

  it.each([
    [{ target_type: null }, { kind: 'never', target_item_id: 'suit' }],
    [{ target_type: 'suit' }, { kind: 'never', target_type: 'suit' }],
  ])('removes a rule where it is held, and puts the same one back', async (target, again) => {
    rules = [rule('held', 'never', 'belt', { item_id: 'belt', theirs: true, ...target })];
    show();
    fireEvent.click(await screen.findByRole('button', { name: /^Remove rule: Black belt, Set on that piece/ }));
    const undo = await screen.findByRole('button', { name: 'Undo' });
    expect(api.delete).toHaveBeenCalledWith('/items/belt/rules/held');
    expect(screen.queryByRole('list')).toBeNull();
    expect(screen.getByRole('status')).toHaveTextContent('Removed: Black belt');
    expect(undo).toHaveFocus();
    fireEvent.click(undo);
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull());
    expect(api.post).toHaveBeenCalledWith('/items/belt/rules', again);
  });

  it('keeps a rule that could not be removed, and Undo that could not be done', async () => {
    rules = [rule('one', 'with', 'tie')];
    vi.mocked(api.delete).mockRejectedValueOnce(new ApiError('down', 500, {}));
    show();
    const remove = await screen.findByRole('button', { name: 'Remove rule: Navy tie' });
    fireEvent.click(remove);
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not save. Try again.');
    expect(remove).toBeInTheDocument();
    fireEvent.click(remove);
    vi.mocked(api.post).mockRejectedValueOnce(refusal(409, 'RULE_CONFLICT'));
    fireEvent.click(await screen.findByRole('button', { name: 'Undo' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Remove the opposite rule first.');
    expect(screen.getByRole('button', { name: 'Undo' })).toBeInTheDocument();
  });

  it('keeps Undo until the next rule is off, also while a rule is added', async () => {
    rules = [rule('one', 'with', 'tie'), rule('two', 'with', 'belt')];
    show();
    fireEvent.click(await screen.findByRole('button', { name: 'Remove rule: Navy tie' }));
    await screen.findByText('Removed: Navy tie');
    vi.mocked(api.delete).mockRejectedValueOnce(new ApiError('down', 500, {}));
    fireEvent.click(screen.getByRole('button', { name: 'Remove rule: Black belt' }));
    await screen.findByRole('alert');
    expect(screen.getByText('Removed: Navy tie')).toBeInTheDocument();
    const dialog = await openPicker('Add a rule');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Close' }));
    const next = await screen.findByRole('button', { name: 'Remove rule: Black belt' });
    expect(screen.getByText('Removed: Navy tie')).toBeInTheDocument();
    fireEvent.click(next);
    await screen.findByText('Removed: Black belt');
    expect(screen.queryByText('Removed: Navy tie')).toBeNull();
  });

  it('tells two rules with the same piece apart by name', async () => {
    rules = [
      rule('one', 'never', 'belt'),
      rule('two', 'never', 'belt', { item_id: 'belt', theirs: true, target_type: 'suit' }),
    ];
    show();
    fireEvent.click(await screen.findByRole('button', { name: 'Remove rule: Black belt, Set on that piece for Suit (any)' }));
    await waitFor(() => expect(api.delete).toHaveBeenCalledWith('/items/belt/rules/two'));
    await screen.findByRole('button', { name: 'Remove rule: Black belt' });
  });

  describe('a save that ends after its picker was closed', () => {
    let answer: { resolve: () => void; reject: (error: Error) => void };
    const closeWhileSaving = async () => {
      vi.mocked(api.post).mockImplementation(() => new Promise((resolve, reject) => { answer = { resolve: () => resolve({}), reject }; }));
      show();
      const dialog = await openPicker();
      fireEvent.click(within(dialog).getByRole('button', { name: /Black belt/ }));
      await waitFor(() => expect(api.post).toHaveBeenCalled());
      fireEvent.click(within(dialog).getByRole('button', { name: 'Close' }));
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    };

    it('says why it was refused in the section', async () => {
      await closeWhileSaving();
      await act(async () => answer.reject(refusal(409, 'RULE_CONFLICT')));
      expect(await screen.findByRole('alert')).toHaveTextContent('Remove the opposite rule first.');
    });

    it('leaves a picker opened since alone', async () => {
      await closeWhileSaving();
      const next = await openPicker();
      rules = [rule('new', 'with', 'belt')];
      await act(async () => answer.resolve());
      // The list behind it is fresh, so the save has ended.
      await screen.findByRole('button', { name: 'Remove rule: Black belt', hidden: true });
      expect(next).toBeInTheDocument();
    });
  });

  it('shows no old list when the refresh after a change fails, and keeps Undo', async () => {
    rules = [rule('one', 'with', 'tie'), rule('two', 'with', 'belt')];
    const answer = vi.mocked(api.get).getMockImplementation()!;
    show();
    const remove = await screen.findByRole('button', { name: 'Remove rule: Navy tie' });
    vi.mocked(api.get).mockImplementation((async () => { throw new ApiError('no', 403, {}); }) as typeof api.get);
    fireEvent.click(remove);
    const again = await screen.findByRole('button', { name: /Could not load the rules/ });
    expect(screen.queryByRole('list')).toBeNull();
    expect(await screen.findByRole('button', { name: 'Undo' })).toBeInTheDocument();
    vi.mocked(api.get).mockImplementation(answer);
    fireEvent.click(again);
    expect(rows(await list('Wear with'))).toEqual(['Black belt']);
  });

  it('takes a rule that is already gone off the list, with nothing to undo', async () => {
    rules = [rule('one', 'with', 'tie')];
    vi.mocked(api.delete).mockImplementation(async () => {
      rules = [];
      throw new ApiError('Rule not found', 404, {});
    });
    show();
    fireEvent.click(await screen.findByRole('button', { name: 'Remove rule: Navy tie' }));
    await screen.findByRole('button', { name: START });
    expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows nothing for a piece that is not owned', async () => {
    const answer = vi.mocked(api.get).getMockImplementation()!;
    let refuse = () => {};
    vi.mocked(api.get).mockImplementation(((path: string) => (path === '/items/suit/rules'
      ? new Promise((_resolve, reject) => { refuse = () => reject(refusal(422, 'RULE_PIECE_NOT_OWNED')); })
      : answer(path))) as typeof api.get);
    const { container } = show();
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/items/suit/rules'));
    expect(screen.queryByRole('button')).toBeNull();
    await act(async () => refuse());
    await waitFor(() => expect(container).toBeEmptyDOMElement());
    expect(api.get).toHaveBeenCalledTimes(1);
  });

  it('says when the rules could not be loaded instead of showing none', async () => {
    const answer = vi.mocked(api.get).getMockImplementation()!;
    vi.mocked(api.get).mockImplementation((async (path: string) => {
      if (path.endsWith('/rules')) throw new ApiError('no', 403, {});
      return answer(path);
    }) as typeof api.get);
    show();
    fireEvent.click(await screen.findByRole('button', { name: /Could not load the rules/ }));
    expect(screen.queryByRole('button', { name: START })).toBeNull();
    vi.mocked(api.get).mockImplementation(answer);
    fireEvent.click(await screen.findByRole('button', { name: /Could not load the rules/ }));
    await screen.findByRole('button', { name: START });
  });
});
