import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import ConsideringPiecePage from '@/app/dashboard/considering/[id]/page';
import { createQueryClient } from '@/lib/query-client';
import { sessionMock, translationMock } from './setup';

vi.mock('next/navigation', () => ({ useParams: () => ({ id: 'belt' }) }));
vi.mock('@/lib/hooks/use-outfit-title', () => ({ useOutfitTitle: () => () => 'Look' }));
vi.mock('@/lib/hooks/use-translated-constants', () => ({ useTypeLabel: () => (value: string) => value, useOccasionLabel: () => (value: string) => value }));

const full = {
  state: 'considering', passed_reason: null as string | null, source_url: 'https://www.shop.example/belt' as string | null,
  price: '43.19' as string | null, currency: 'USD', planned_size: '35 mm' as string | null,
  item: { id: 'belt', name: 'Buffalo belt' as string | null, brand: 'Anson' as string | null, notes: 'Fits jeans.' as string | null,
    status: 'ready', is_archived: false, type: 'belt', image_url: '/belt.jpg' as string | null },
};
const bare = { ...full, source_url: null, price: null, planned_size: null,
  item: { ...full.item, brand: null, notes: null, image_url: null } };
const evidence = {
  sources: {}, facts: [], size: { status: 'unknown', recommended_size_fact_ids: [] }, skip: { status: 'no_match' },
  feel: { references: [], fiber_notes: [] },
  duplicates: { matches: [], unresolved: [{ item_id: 'old', comparisons: [{ status: 'match' }, { status: 'match' }, { status: 'match' }] }] },
};

let entry: typeof full | null;
let failSave: boolean;
let client: ReturnType<typeof createQueryClient>;
beforeEach(() => {
  translationMock.includeNamespace = true;
  sessionMock.status = 'authenticated';
  sessionMock.data = { accessToken: 'piece-token', expires: '2099-01-01', user: { email: 'piece@example.test' } };
  entry = structuredClone(full);
  failSave = false;
  client = createQueryClient();
  client.setDefaultOptions({ queries: { retry: false } });
  vi.stubGlobal('confirm', vi.fn(() => true));
  vi.mocked(fetch).mockReset();
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    const address = new URL(String(url), 'http://test').pathname.replace('/api/v1', '');
    const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    if (options?.method === 'PATCH') {
      if (failSave) return reply({ detail: 'Broken' }, 500);
      const { notes, ...fields } = JSON.parse(String(options.body));
      Object.assign(entry!, fields);
      if (notes !== undefined) entry!.item.notes = notes;
      return reply(entry);
    }
    if (options?.method === 'POST') {
      entry!.state = address.endsWith('/passed') ? 'passed' : address.endsWith('/bought') ? 'bought' : 'considering';
      entry!.passed_reason = options.body ? JSON.parse(String(options.body)).reason ?? null : null;
      return reply(entry);
    }
    if (address === '/considering') return reply(entry ? [entry] : []);
    if (address === '/considering/belt') return entry ? reply(entry) : reply({ detail: 'Shelf item not found' }, 404);
    if (address === '/considering/belt/fit-evidence') return reply(evidence);
    if (address === '/items/old') return reply({ id: 'old', name: 'Black belt', wear_count: 6, image_url: '/old.jpg' });
    if (address === '/outfits') return reply({ outfits: [{ id: 'look1', card_image_url: '/look.jpg', scheduled_for: '2026-12-21', items: [] }], total: 1, page: 1, has_more: false });
    return reply({ detail: 'Not found' }, 404);
  });
});
afterEach(() => {
  client.clear();
  translationMock.includeNamespace = false;
  sessionMock.data = null;
  sessionMock.status = 'unauthenticated';
  vi.unstubAllGlobals();
});

const label = (key: string) => `wardrobe.considering.${key}`;
const open = () => render(<QueryClientProvider client={client}><ConsideringPiecePage /></QueryClientProvider>);
const posts = () => vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method === 'POST');
const button = (key: string) => screen.getByRole('button', { name: label(key) });
const heading = () => screen.findByRole('heading', { level: 1 });

it('shows a full piece with the similar one owned, and sends no buy check', async () => {
  open();
  expect(await heading()).toHaveTextContent('Buffalo belt');
  expect(screen.getByRole('img', { name: 'Buffalo belt' })).toHaveAttribute('src', '/belt.jpg');
  expect(screen.getByText('$43.19')).toBeInTheDocument();
  expect(screen.getByText('35 mm')).toBeInTheDocument();
  expect(screen.getByText('Fits jeans.')).toBeInTheDocument();
  const shop = screen.getByRole('link', { name: label('page.openShop') });
  expect(shop).toHaveAttribute('href', full.source_url);
  expect(shop).toHaveAttribute('target', '_blank');
  expect(shop).toHaveAttribute('rel', 'noopener noreferrer');
  expect(shop).toHaveAttribute('referrerpolicy', 'no-referrer');
  expect(await screen.findByText(label('page.yours'))).toBeInTheDocument();
  expect(await screen.findByRole('img', { name: 'Look' })).toHaveAttribute('src', '/look.jpg');
  expect(button('pass')).toBeEnabled();
  expect(button('bought')).toBeEnabled();
  expect(screen.getByRole('button', { name: label('buyCheck.checkItem') })).toBeEnabled();
  expect(posts()).toHaveLength(0);
});

it('shows a piece with only a name, without empty parts', async () => {
  entry = structuredClone(bare);
  evidence.duplicates.unresolved[0].comparisons.pop();
  try {
    open();
    expect(await heading()).toHaveTextContent('Buffalo belt');
    fireEvent.click(screen.getByRole('button', { name: label('page.evidence') }));
    await screen.findByText(label('page.noSkipMatch'));
    expect(screen.queryByRole('img')).not.toBeInTheDocument();
    expect(screen.queryByText(label('size'))).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: label('page.openShop') })).not.toBeInTheDocument();
    expect(screen.queryByText(label('page.yours'))).not.toBeInTheDocument();
  } finally {
    evidence.duplicates.unresolved[0].comparisons.push({ status: 'match' });
  }
});

it('says a bought piece is bought and offers only what is still possible', async () => {
  entry!.state = 'bought';
  open();
  expect(await screen.findByText(label('page.boughtState'))).toBeInTheDocument();
  expect(screen.getByRole('link', { name: label('inWardrobe') })).toHaveAttribute('href', '/dashboard/wardrobe?item=belt');
  for (const key of ['pass', 'bought', 'page.editNote', 'wearWith', 'page.evidence']) {
    expect(screen.queryByRole('button', { name: label(key) })).not.toBeInTheDocument();
  }
});

it('says why a piece was passed and moves it back', async () => {
  Object.assign(entry!, { state: 'passed', passed_reason: 'Too wide' });
  open();
  expect(await screen.findByText('Too wide')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: label('bought') })).not.toBeInTheDocument();
  fireEvent.click(button('restore'));
  expect(await screen.findByRole('button', { name: label('bought') })).toBeInTheDocument();
});

it('passes with a reason, then says it was passed', async () => {
  open();
  await heading();
  fireEvent.click(button('pass'));
  const dialog = within(screen.getByRole('dialog'));
  fireEvent.click(dialog.getByRole('button', { name: 'common.save' }));
  expect(dialog.getByRole('alert')).toHaveTextContent(label('reasonRequired'));
  expect(posts()).toHaveLength(0);
  fireEvent.change(dialog.getByLabelText(label('reason')), { target: { value: 'Too wide' } });
  fireEvent.click(dialog.getByRole('button', { name: 'common.save' }));
  expect(await screen.findByText(label('page.passedState'))).toBeInTheDocument();
});

it('asks before buying, then says it was bought', async () => {
  open();
  await heading();
  vi.mocked(confirm).mockReturnValueOnce(false);
  fireEvent.click(button('bought'));
  expect(posts()).toHaveLength(0);
  fireEvent.click(button('bought'));
  expect(await screen.findByText(label('page.boughtState'))).toBeInTheDocument();
});

it('says a piece of another person is not found', async () => {
  entry = null;
  open();
  expect(await screen.findByRole('alert')).toHaveTextContent(label('page.notFound'));
  expect(screen.queryByRole('heading', { level: 1 })).not.toBeInTheDocument();
});

it('does not link or save a link that is not http', async () => {
  entry!.source_url = 'javascript:alert(1)';
  open();
  await heading();
  expect(screen.queryByRole('link', { name: label('page.openShop') })).not.toBeInTheDocument();
  fireEvent.click(button('page.editNote'));
  fireEvent.change(screen.getByLabelText(label('page.link')), { target: { value: 'ftp://shop.example/a' } });
  fireEvent.click(screen.getByRole('button', { name: 'common.save' }));
  expect(screen.getByRole('alert')).toHaveTextContent(label('page.badLink'));
  expect(vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method === 'PATCH')).toHaveLength(0);
});

it('keeps what was typed when a save fails, then saves it', async () => {
  failSave = true;
  open();
  await heading();
  fireEvent.click(button('page.editNote'));
  const note = screen.getByLabelText(label('page.note'));
  fireEvent.change(note, { target: { value: 'Ask about width' } });
  fireEvent.click(screen.getByRole('button', { name: 'common.save' }));
  expect(await screen.findByRole('alert')).toHaveTextContent(label('failed'));
  expect(note).toHaveValue('Ask about width');
  failSave = false;
  fireEvent.click(screen.getByRole('button', { name: 'common.save' }));
  await waitFor(() => expect(screen.queryByLabelText(label('page.note'))).not.toBeInTheDocument());
  expect(screen.getByText('Ask about width')).toBeInTheDocument();
  const [, options] = vi.mocked(fetch).mock.calls.filter(([, request]) => request?.method === 'PATCH')[1];
  expect(JSON.parse(String(options!.body))).toEqual({ notes: 'Ask about width' });
});
