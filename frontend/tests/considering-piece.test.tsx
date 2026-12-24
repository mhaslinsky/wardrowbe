import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { toast } from 'sonner';
import ConsideringPiecePage from '@/app/dashboard/considering/[id]/page';
import { createQueryClient } from '@/lib/query-client';
import { sessionMock, translationMock } from './setup';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('next/navigation', () => ({ useParams: () => ({ id: 'belt' }) }));
vi.mock('@/lib/hooks/use-outfit-title', () => ({ useOutfitTitle: () => () => 'Look' }));
vi.mock('@/lib/hooks/use-translated-constants', () => ({ useTypeLabel: () => (value: string) => value, useColorLabel: () => (value: string) => value, useOccasionLabel: () => (value: string) => value }));

const full = {
  state: 'considering', passed_reason: null as string | null, source_url: 'https://www.shop.example/belt' as string | null,
  price: '43.19' as string | null, currency: 'USD', planned_size: '35 mm' as string | null,
  item: { id: 'belt', name: 'Buffalo belt' as string | null, brand: 'Anson' as string | null, notes: 'Fits jeans.' as string | null,
    status: 'ready', is_archived: false, type: 'belt', image_url: '/belt.jpg' as string | null },
};
const bare = { ...full, source_url: null, price: null, planned_size: null,
  item: { ...full.item, brand: null, notes: null, image_url: null } };
const evidence = {
  sources: {} as Record<string, { item_id?: string; excerpt?: string }>, facts: [], size: { status: 'unknown', recommended_size_fact_ids: [] },
  skip: { status: 'no_match', unresolved: [] as unknown[] },
  feel: { references: [], fiber_notes: [] as { source_id: string; quote: string }[] },
  duplicates: { matches: [], unresolved: [{ item_id: 'old', comparisons: [{ status: 'match' }, { status: 'match' }, { status: 'match' }] }] },
};

let entry: typeof full | null;
let failSave: boolean;
let holdSave: Promise<void> | null;
let holdPost: Promise<void> | null;
let patchStatus: number;
let wearPages: unknown[][] | null;
let client: ReturnType<typeof createQueryClient>;
beforeEach(() => {
  translationMock.includeNamespace = true;
  sessionMock.status = 'authenticated';
  sessionMock.data = { accessToken: 'piece-token', expires: '2099-01-01', user: { email: 'piece@example.test' } };
  entry = structuredClone(full);
  failSave = false;
  holdSave = null;
  holdPost = null;
  patchStatus = 500;
  wearPages = null;
  sessionStorage.clear();
  evidence.sources = {};
  evidence.feel.fiber_notes = [];
  evidence.skip = { status: 'no_match', unresolved: [] };
  vi.mocked(toast.error).mockClear();
  client = createQueryClient();
  client.setDefaultOptions({ queries: { retry: false } });
  vi.stubGlobal('confirm', vi.fn(() => true));
  vi.mocked(fetch).mockReset();
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    const address = new URL(String(url), 'http://test').pathname.replace('/api/v1', '');
    const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    if (options?.method === 'PATCH') {
      await holdSave;
      if (failSave) return reply({ detail: 'Broken' }, patchStatus);
      const { notes, ...fields } = JSON.parse(String(options.body));
      Object.assign(entry!, fields);
      if (notes !== undefined) entry!.item.notes = notes;
      return reply(entry);
    }
    if (options?.method === 'POST') {
      await holdPost;
      if (address === '/considering/belt/buy-check') {
        return reply({ status: 'insufficient', percentage: null, pluses: [], minuses: [], unknowns: [], near_duplicate: false, outfits: { status: 'unknown' } });
      }
      const next = { '/considering/belt/passed': 'passed', '/considering/belt/bought': 'bought', '/considering/belt/restore': 'considering' }[address];
      if (!next) return reply({ detail: 'Not found' }, 404);
      entry!.state = next;
      entry!.passed_reason = options.body ? JSON.parse(String(options.body)).reason ?? null : null;
      return reply(entry);
    }
    if (address === '/considering') return reply(entry ? [entry] : []);
    if (address === '/considering/belt') return entry ? reply(entry) : reply({ detail: 'Shelf item not found' }, 404);
    if (address === '/considering/belt/fit-evidence') return reply(evidence);
    if (address === '/items/old') return reply({ id: 'old', name: 'Black belt', wear_count: 6, image_url: '/old.jpg' });
    // look1 was worn with a photo, look2 is only planned, look3 is a drawing of a worn day.
    if (address === '/items/old/history') return reply([
      { id: 'h1', wear_id: 'w1', worn_at: '2026-12-17', outfit: { id: 'look1' } },
      { id: 'h3', wear_id: 'w3', worn_at: '2026-12-10', outfit: { id: 'look3' } },
    ]);
    if (address === '/wears' && wearPages) {
      // As a network does, so the page renders between asking and answering.
      await new Promise((done) => setTimeout(done, 0));
      const page = Number(new URL(String(url), 'http://test').searchParams.get('page'));
      return reply({ wears: wearPages[page - 1], total: wearPages.length, page, has_more: page < wearPages.length });
    }
    if (address === '/wears') return reply({ total: 3, page: 1, has_more: false, wears: [
      { wear_id: 'other', local_date: '2026-12-19', outfit: { id: 'look2', selfie_photo: { image_url: '/other.jpg' }, card_image_url: '/other.jpg', items: [] } },
      { wear_id: 'w1', local_date: '2026-12-17', outfit: { id: 'look1', selfie_photo: { image_url: '/look.jpg' }, card_image_url: '/look.jpg', items: [] } },
      { wear_id: 'w3', local_date: '2026-12-10', outfit: { id: 'look3', selfie_photo: null, card_image_url: '/drawing.jpg', items: [] } },
    ] });
    if (address === '/outfits') return reply({ outfits: [{ id: 'plan', card_image_url: '/plan.jpg', scheduled_for: '2027-01-05', items: [] }], total: 1, page: 1, has_more: false });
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
  expect(document.querySelector('.clothes-picture')).not.toHaveClass('bg-plate');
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
    await waitFor(() => expect(client.isFetching()).toBe(0));
    expect(vi.mocked(fetch).mock.calls.filter(([url]) => String(url).includes('/items/old'))).toHaveLength(0);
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

const patches = () => vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method === 'PATCH').map(([, options]) => JSON.parse(String(options!.body)));
const save = () => fireEvent.click(screen.getByRole('button', { name: 'common.save' }));
async function edit(text: string) {
  await heading();
  fireEvent.click(button('page.editNote'));
  fireEvent.change(screen.getByLabelText(label('page.note')), { target: { value: text } });
}

it('says whose each fabric note is, this piece first', async () => {
  evidence.sources = { a: { item_id: 'old' }, b: { item_id: 'belt' } };
  evidence.feel.fiber_notes = [{ source_id: 'a', quote: 'Stiff nylon' }, { source_id: 'b', quote: 'Full grain' }];
  open();
  await heading();
  fireEvent.click(button('page.evidence'));
  await waitFor(() => expect(screen.getByText(/Stiff nylon/)).toHaveTextContent('Black belt'));
  const mine = screen.getByText(/Full grain/);
  expect(mine).toHaveTextContent(label('page.thisPiece'));
  expect(mine.compareDocumentPosition(screen.getByText(/Stiff nylon/))).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
});

it.each([
  ['no_match', [], 'page.noSkipMatch'],
  ['unresolved', [], 'page.noSkipMatch'],
  ['unresolved', [{}], 'page.skipUnchecked'],
])('words a %s skip check honestly', async (status, unresolved, shown) => {
  evidence.skip = { status, unresolved };
  open();
  await heading();
  fireEvent.click(button('page.evidence'));
  expect(await screen.findByText(label(shown))).toBeInTheDocument();
});

it('pictures only days this piece was worn', async () => {
  open();
  const picture = await screen.findByRole('img', { name: 'Look' });
  expect(picture).toHaveAttribute('src', '/look.jpg');
  expect(screen.getAllByRole('img', { name: 'Look' })).toHaveLength(1);
});

it('keeps words typed while a save is on its way', async () => {
  let finish!: () => void;
  holdSave = new Promise((resolve) => { finish = resolve; });
  open();
  await edit('First');
  save();
  fireEvent.change(screen.getByLabelText(label('page.note')), { target: { value: 'First and second' } });
  finish();
  await waitFor(() => expect(screen.getByRole('button', { name: 'common.save' })).toBeEnabled());
  expect(screen.getByLabelText(label('page.note'))).toHaveValue('First and second');
  save();
  await waitFor(() => expect(screen.queryByLabelText(label('page.note'))).not.toBeInTheDocument());
  expect(patches()).toEqual([{ notes: 'First' }, { notes: 'First and second' }]);
});

it('says when a save fails after the page was left, and keeps the draft', async () => {
  let finish!: () => void;
  holdSave = new Promise((resolve) => { finish = resolve; });
  failSave = true;
  const view = open();
  await edit('Ask about width');
  save();
  view.unmount();
  finish();
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith(label('page.saveFailedLeft')));
  open();
  expect(await screen.findByLabelText(label('page.note'))).toHaveValue('Ask about width');
});

it('keeps an unsaved draft until it is cancelled', async () => {
  const view = open();
  await edit('Half a thought');
  view.unmount();
  open();
  expect(await screen.findByLabelText(label('page.note'))).toHaveValue('Half a thought');
  fireEvent.click(screen.getByRole('button', { name: 'common.cancel' }));
  expect(sessionStorage.length).toBe(0);
});

it('sends only what was changed, even when the other field changed elsewhere', async () => {
  open();
  await edit('Mine');
  entry!.source_url = 'https://elsewhere.example/belt';
  await client.refetchQueries({ queryKey: ['considering'] });
  await screen.findByRole('link', { name: label('page.openShop') });
  save();
  await waitFor(() => expect(patches()).toEqual([{ notes: 'Mine' }]));
});

it('keeps the buy check answer when a note is saved', async () => {
  open();
  await heading();
  fireEvent.click(screen.getByRole('button', { name: label('buyCheck.checkItem') }));
  await screen.findByText(label('buyCheck.insufficient'));
  await edit('A new note');
  save();
  await waitFor(() => expect(screen.queryByLabelText(label('page.note'))).not.toBeInTheDocument());
  expect(screen.getByText(label('buyCheck.insufficient'))).toBeInTheDocument();
});

const worn = (id: string, day: string) => ({ wear_id: id, local_date: day, outfit: { id: `of-${id}`, selfie_photo: { image_url: `/${id}.jpg` }, items: [] } });
const wearRequests = () => vi.mocked(fetch).mock.calls.map(([url]) => String(url)).filter((url) => url.includes('/wears'));

it('finds photos by wear, whatever its date, and stops once the own wears are through', async () => {
  wearPages = [[worn('other', '2026-12-20')], [worn('w1', '2026-12-18'), worn('w3', '2026-11-01')], [worn('older', '2026-10-01')]];
  open();
  expect(await screen.findAllByRole('img', { name: 'Look' })).toHaveLength(2);
  await waitFor(() => expect(client.isFetching()).toBe(0));
  expect(wearRequests()).toHaveLength(2);
  expect(wearRequests().join()).not.toContain('date_from');
});

it('offers no note editing while a note is being saved, also after leaving and coming back', async () => {
  let finish!: () => void;
  holdSave = new Promise((resolve) => { finish = resolve; });
  const view = open();
  await edit('New words');
  save();
  fireEvent.click(screen.getByRole('button', { name: 'common.cancel' }));
  expect(button('page.editNote')).toBeDisabled();
  view.unmount();
  open();
  expect(await screen.findByRole('button', { name: label('page.editNote') })).toBeDisabled();
  finish();
  await waitFor(() => expect(button('page.editNote')).toBeEnabled());
  fireEvent.click(button('page.editNote'));
  expect(screen.getByLabelText(label('page.note'))).toHaveValue('New words');
});

it('takes no words while the piece is being marked bought', async () => {
  let finish!: () => void;
  holdPost = new Promise((resolve) => { finish = resolve; });
  open();
  await heading();
  fireEvent.click(button('bought'));
  await waitFor(() => expect(button('page.editNote')).toBeDisabled());
  finish();
  expect(await screen.findByText(label('page.boughtState'))).toBeInTheDocument();
});

it.each([
  ['a link that is not http', 'ftp://shop.example/a', 500, 0],
  ['a link the server refuses', 'https://shop.example/a', 422, 1],
])('buys nothing with %s, and says it is the link', async (_, link, status, sent) => {
  failSave = true;
  patchStatus = status;
  open();
  await heading();
  fireEvent.click(button('page.editNote'));
  fireEvent.change(screen.getByLabelText(label('page.link')), { target: { value: link } });
  fireEvent.click(button('bought'));
  expect(await screen.findByRole('alert')).toHaveTextContent(label('page.badLink'));
  expect(screen.queryByText(label('draftNotSaved'))).not.toBeInTheDocument();
  expect(patches()).toHaveLength(sent);
  expect(posts()).toHaveLength(0);
});

it('looks for worn pictures in no more than two pages of wears', async () => {
  wearPages = [[worn('a', '2026-12-20')], [worn('w1', '2026-12-18')], [worn('b', '2026-12-17')], [worn('w3', '2026-12-16')]];
  open();
  expect(await screen.findByRole('img', { name: 'Look' })).toHaveAttribute('src', '/w1.jpg');
  // Lets the effect of that render ask for another page, if it is going to.
  await act(async () => {});
  await waitFor(() => expect(client.isFetching()).toBe(0));
  expect(wearRequests()).toHaveLength(2);
});

it('saves unsaved words before marking a piece bought', async () => {
  open();
  await edit('Got it in navy');
  fireEvent.click(button('bought'));
  expect(await screen.findByText(label('page.boughtState'))).toBeInTheDocument();
  expect(patches()).toEqual([{ notes: 'Got it in navy' }]);
  expect(entry!.item.notes).toBe('Got it in navy');
  expect(sessionStorage.length).toBe(0);
});

it('buys nothing when the unsaved words cannot be saved', async () => {
  failSave = true;
  open();
  await edit('Got it in navy');
  fireEvent.click(button('bought'));
  expect(await screen.findByText(label('draftNotSaved'))).toBeInTheDocument();
  expect(posts()).toHaveLength(0);
  expect(screen.getByLabelText(label('page.note'))).toHaveValue('Got it in navy');
});

it('shows a photo that two days share once', async () => {
  const day = (id: string, date: string) => ({ wear_id: id, local_date: date, outfit: { id: 'look1', selfie_photo: { image_url: '/look.jpg' }, items: [] } });
  wearPages = [[day('w1', '2026-12-17'), day('w3', '2026-12-10')]];
  open();
  expect(await screen.findAllByRole('img', { name: 'Look' })).toHaveLength(1);
});
