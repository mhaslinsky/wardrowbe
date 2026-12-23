import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import ConsideringPage from '@/app/dashboard/considering/page';
import { combinedCount } from '@/lib/hooks/use-considering';
import { createQueryClient } from '@/lib/query-client';
import { sessionMock, translationMock } from './setup';

const entry = {
  state: 'considering', passed_reason: null as string | null, source_url: 'https://shop.example/shirt',
  price: '29.50', currency: 'USD', planned_size: 'XL',
  item: { id: 'shirt1', name: 'Linen shirt', brand: 'Acme', image_url: '/shirt.jpg' },
};
let saved: typeof entry[];
let client: ReturnType<typeof createQueryClient>;
let conflict: boolean;
beforeEach(() => {
  translationMock.includeNamespace = true;
  sessionMock.status = 'authenticated';
  sessionMock.data = { accessToken: 'shelf-token', expires: '2099-01-01', user: { email: 'shelf@example.test' } };
  saved = [structuredClone(entry)];
  conflict = false;
  client = createQueryClient();
  client.setDefaultOptions({ queries: { retry: false } });
  vi.stubGlobal('confirm', vi.fn(() => true));
  vi.mocked(fetch).mockReset();
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    const address = String(url);
    const current = saved[0];
    if (options?.method === 'POST' || options?.method === 'PATCH') {
      if (conflict) {
        current.state = 'bought';
        return new Response(JSON.stringify({ detail: 'Item already bought' }), { status: 409 });
      }
      const body = options.body ? JSON.parse(String(options.body)) : {};
      if (options.method === 'PATCH') {
        current.item.name = body.name;
        Object.assign(current, { price: body.price, currency: body.currency, planned_size: body.planned_size });
      } else {
        current.state = address.endsWith('/bought') ? 'bought' : address.endsWith('/passed') ? 'passed' : 'considering';
        current.passed_reason = body.reason ?? null;
      }
      return new Response(JSON.stringify(current));
    }
    if (address.includes('/items')) return new Response(JSON.stringify({ items: [], total: 7 }));
    const state = new URL(address, 'http://test').searchParams.get('state') ?? 'considering';
    return new Response(JSON.stringify(saved.filter((value) => value.state === state)));
  });
});
afterEach(() => {
  client.clear();
  translationMock.includeNamespace = false;
  sessionMock.data = null;
  sessionMock.status = 'unauthenticated';
  vi.unstubAllGlobals();
});
function openPage() { render(<QueryClientProvider client={client}><ConsideringPage /></QueryClientProvider>); }
const label = (key: string) => `wardrobe.considering.${key}`;
const button = (key: string) => screen.getByRole('button', { name: ['edit', 'cancel'].includes(key) ? `common.${key}` : label(key) });
const pieceMenu = () => screen.getByRole('button', { name: label('pieceMenu') });
async function openPiece(name = 'Linen shirt') { await screen.findByText(name); fireEvent.click(pieceMenu()); }
const toggle = () => fireEvent.click(screen.getAllByRole('button', { name: label('passed') })[0]);
function submitDialog() { fireEvent.submit(within(screen.getByRole('dialog')).getByRole('button', { name: 'common.save' }).closest('form')!); }
function writes() { return vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method !== 'GET'); }

it('lists the photo, name, brand, safe source link, currency price and planned size', async () => {
  openPage();
  expect(await screen.findByRole('heading', { name: 'Linen shirt' })).toBeInTheDocument();
  fireEvent.click(pieceMenu());
  expect(screen.getByRole('img', { name: 'Linen shirt' })).toHaveAttribute('src', '/shirt.jpg');
  expect(screen.getByText('Acme')).toBeInTheDocument();
  expect(screen.getByText('$29.50')).toBeInTheDocument();
  expect(screen.getByText('XL')).toBeInTheDocument();
  const source = screen.getByRole('link', { name: label('source') });
  expect(source).toHaveAttribute('href', entry.source_url);
  expect(source).toHaveAttribute('target', '_blank');
  expect(source).toHaveAttribute('rel', 'noopener noreferrer');
});
it('shows distinct empty states for both tabs', async () => {
  saved = []; openPage();
  expect(await screen.findByText(label('empty'))).toBeInTheDocument();
  toggle();
  expect(await screen.findByText(label('emptyPassed'))).toBeInTheDocument();
});
it('confirms Bought it, removes it from the shelf and links to the wardrobe', async () => {
  openPage(); await openPiece();
  vi.mocked(confirm).mockReturnValueOnce(false);
  fireEvent.click(button('bought'));
  expect(writes()).toHaveLength(0);
  fireEvent.click(button('bought'));
  expect(confirm).toHaveBeenCalledWith(label('buyConfirm'));
  expect(await screen.findByText(label('empty'))).toBeInTheDocument();
  expect(screen.getByRole('link', { name: label('inWardrobe') })).toHaveAttribute('href', '/dashboard/wardrobe?item=shirt1');
});
it('requires a typed reason, passes the item and shows its reason on Passed', async () => {
  openPage(); await openPiece(); fireEvent.click(button('pass'));
  const reason = screen.getByLabelText(label('reason'));
  expect(reason).toBeRequired();
  fireEvent.change(reason, { target: { value: '   ' } }); submitDialog();
  expect(await screen.findByRole('alert')).toHaveTextContent(label('reasonRequired'));
  expect(writes()).toHaveLength(0);
  fireEvent.change(reason, { target: { value: ' Too short ' } }); submitDialog();
  await screen.findByText(label('empty'));
  toggle();
  expect(await screen.findByText('Too short')).toBeInTheDocument();
});
it('moves a passed item back to Considering', async () => {
  saved[0].state = 'passed'; saved[0].passed_reason = 'Too short';
  openPage(); await screen.findByText(label('empty')); toggle();
  await screen.findByText('Too short'); fireEvent.click(pieceMenu()); fireEvent.click(button('restore'));
  await screen.findByText(label('emptyPassed')); toggle();
  expect(await screen.findByText('Linen shirt')).toBeInTheDocument();
  expect(screen.queryByText('Too short')).not.toBeInTheDocument();
});
it('edits name and purchase fields and resets the dialog after cancel', async () => {
  openPage(); await openPiece(); fireEvent.click(button('edit'));
  fireEvent.change(screen.getByLabelText(label('name')), { target: { value: 'Discard me' } });
  fireEvent.click(button('cancel')); fireEvent.click(button('edit'));
  expect(screen.getByLabelText(label('name'))).toHaveValue('Linen shirt');
  for (const [key, value] of [['name', 'Blue shirt'], ['price', '0'], ['currency', 'EUR'], ['size', 'L']]) {
    fireEvent.change(screen.getByLabelText(label(key)), { target: { value } });
  }
  submitDialog();
  expect(await screen.findByRole('heading', { name: 'Blue shirt' })).toBeInTheDocument();
  expect(screen.getByText('€0.00')).toBeInTheDocument();
  expect(screen.getByText('L')).toBeInTheDocument();
});
it('shows a 409 error and refetches the shelf', async () => {
  openPage(); await openPiece(); conflict = true;
  fireEvent.click(button('bought'));
  expect(await screen.findByRole('alert')).toHaveTextContent(label('conflict'));
  await screen.findByText(label('empty'));
  expect(screen.queryByText('Linen shirt')).not.toBeInTheDocument();
});
it('handles missing purchase fields and clears optional edit fields', async () => {
  Object.assign(saved[0], { source_url: null, price: null, planned_size: null });
  openPage(); await openPiece();
  expect(screen.queryByRole('link', { name: label('source') })).not.toBeInTheDocument();
  fireEvent.click(button('edit')); submitDialog();
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  expect(JSON.parse(String(writes()[0][1]?.body))).toMatchObject({ price: null, planned_size: null });
});
it('rejects malformed purchase fields before writing', async () => {
  openPage(); await openPiece(); fireEvent.click(button('edit'));
  fireEvent.change(screen.getByLabelText(label('currency')), { target: { value: 'XX' } }); submitDialog();
  expect(await screen.findByRole('alert')).toHaveTextContent(label('invalid'));
  expect(writes()).toHaveLength(0);
});
it('shows a load error separately from an empty shelf', async () => {
  vi.mocked(fetch).mockResolvedValue(new Response(JSON.stringify({ detail: 'Unavailable' }), { status: 503 }));
  openPage(); expect(await screen.findByRole('alert')).toHaveTextContent(label('loadFailed'));
  expect(screen.queryByText(label('empty'))).not.toBeInTheDocument();
});

it.each(['bought', 'passed', 'restore'])('applies successful %s before a failed refetch', async (action) => {
  if (action === 'restore') saved[0].state = 'passed';
  openPage();
  if (action === 'restore') {
    await screen.findByText(label('empty'));
    toggle();
  }
  await openPiece();
  const realFetch = vi.mocked(fetch).getMockImplementation()!;
  let written = false;
  vi.mocked(fetch).mockImplementation(async (...args) => {
    if (written && args[1]?.method === 'GET') return new Response(JSON.stringify({ detail: 'Unavailable' }), { status: 503 });
    const response = await realFetch(...args);
    if (args[1]?.method === 'POST') written = true;
    return response;
  });
  if (action === 'passed') {
    fireEvent.click(button('pass'));
    fireEvent.change(screen.getByLabelText(label('reason')), { target: { value: 'Too short' } });
    submitDialog();
  } else fireEvent.click(button(action === 'bought' ? 'bought' : 'restore'));
  await waitFor(() => expect(client.getQueryState(['considering', 'shelf@example.test', action === 'restore' ? 'passed' : 'considering'])?.status).toBe('error'));
  expect(screen.queryByRole('heading', { name: 'Linen shirt' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: label('bought') })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: label('restore') })).not.toBeInTheDocument();
});
it('restores focus to Edit after cancelling its dialog', async () => {
  openPage(); await openPiece();
  const edit = button('edit'); edit.focus(); fireEvent.click(edit);
  fireEvent.click(button('cancel'));
  await waitFor(() => expect(edit).toHaveFocus());
});
it('focuses the page heading when passing removes the dialog opener', async () => {
  openPage(); await openPiece();
  button('pass').focus(); fireEvent.click(button('pass'));
  fireEvent.change(screen.getByLabelText(label('reason')), { target: { value: 'Too short' } });
  submitDialog();
  await waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toHaveFocus());
});
it('invalidates wardrobe item and outfit caches after buying', async () => {
  const keys = [['items'], ['item', 'shirt1'], ['outfits'], ['outfit-wear-history'], ['pendingOutfits'], ['analytics']];
  for (const key of keys) client.setQueryData(key, []);
  openPage(); await openPiece(); fireEvent.click(button('bought'));
  await screen.findByRole('link', { name: label('inWardrobe') });
  for (const key of keys) expect(client.getQueryState(key)?.isInvalidated, key.join('/')).toBe(true);
});

const answerOnce = (status: number, body: unknown) => {
  const real = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (url, options) =>
    options?.method === 'POST' ? new Response(JSON.stringify(body), { status }) : real(url, options));
};

it('says how many outfits a purchase combined', async () => {
  openPage(); await openPiece();
  answerOnce(200, { ...entry, state: 'bought', combined: [{ outfit_id: 'a', from_ids: ['b', 'c'] }] });
  fireEvent.click(button('bought'));
  expect(await screen.findByText(label('combined'))).toBeInTheDocument();
});

it('counts each surviving outfit with the ones folded into it', () => {
  expect(combinedCount([{ outfit_id: 'a', from_ids: ['b', 'c'] }, { outfit_id: 'd', from_ids: ['e'] }])).toBe(5);
  expect(combinedCount([])).toBe(0);
  expect(combinedCount(undefined)).toBe(0);
});

it('shows no combined line when nothing was combined', async () => {
  openPage(); await openPiece();
  answerOnce(200, { ...entry, state: 'bought', combined: [] });
  fireEvent.click(button('bought'));
  await screen.findByRole('link', { name: label('inWardrobe') });
  expect(screen.queryByText(label('combined'), { exact: false })).not.toBeInTheDocument();
});

it('asks to try again when the purchase is busy', async () => {
  openPage(); await openPiece();
  answerOnce(409, { detail: { error_code: 'REGROUP_BUSY', message: 'Try again in a moment' } });
  fireEvent.click(button('bought'));
  expect(await screen.findByRole('alert')).toHaveTextContent(label('busy'));
});

it('shows many pieces, each with its own menu, and both title counts', async () => {
  saved = [entry, { ...entry, item: { ...entry.item, id: 'belt', name: 'Belt' } }, { ...entry, item: { ...entry.item, id: 'boot', name: 'Boot' } }];
  openPage();
  expect(await screen.findByText('Boot')).toBeInTheDocument();
  expect(screen.getAllByRole('listitem')).toHaveLength(3);
  expect(screen.getAllByRole('button', { name: label('pieceMenu') })).toHaveLength(3);
  expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('3');
  await waitFor(() => expect(screen.getByRole('link', { name: /nav\.closet/ })).toHaveTextContent('7'));
});
it('shows the type instead of a missing picture and no price line without a price', async () => {
  Object.assign(saved[0], { price: null, planned_size: null, item: { id: 'shirt1', name: 'Linen shirt', type: 'shirt' } });
  openPage(); await screen.findByText('Linen shirt');
  expect(screen.queryByRole('img')).not.toBeInTheDocument();
  expect(screen.getByText(/shirt$/, { selector: 'div' })).toBeInTheDocument();
  expect(screen.queryByText('$', { exact: false })).not.toBeInTheDocument();
});
it.each([
  ['a shop photo', {}, 'bg-photo-paper'],
  ['a removed background', { original_image_path: 'a/b_orig.jpg' }, 'bg-plate'],
  ['a selected redraw', { photo_redraw: { selected: 'redrawn' } }, 'bg-plate'],
  ['an unselected redraw', { photo_redraw: { selected: 'original' } }, 'bg-photo-paper'],
])('puts %s on its backing', async (kind, extra, backing) => {
  Object.assign(saved[0].item, extra);
  openPage();
  expect((await screen.findByRole('img', { name: 'Linen shirt' })).parentElement).toHaveClass(backing);
});
it('shows only the first line of the note', async () => {
  Object.assign(saved[0].item, { notes: '\n  Goes with navy. \nAvailable sizes: S, M' });
  openPage();
  expect(await screen.findByText('Goes with navy.')).toBeInTheDocument();
  expect(screen.queryByText(/Available sizes/)).not.toBeInTheDocument();
});
it('keeps every action on the piece menu and hides it again', async () => {
  openPage(); await openPiece();
  for (const key of ['wearWith', 'preview', 'bought', 'pass', 'edit']) expect(button(key)).toBeVisible();
  expect(screen.getByRole('button', { name: 'wardrobe.considering.buyCheck.checkItem' })).toBeVisible();
  expect(pieceMenu()).toHaveAttribute('aria-expanded', 'true');
  fireEvent.click(pieceMenu());
  expect(pieceMenu()).toHaveAttribute('aria-expanded', 'false');
  expect(screen.queryByRole('button', { name: label('bought') })).not.toBeInTheDocument();
});
it('adds a piece and reaches Passed from the title line and its menu', async () => {
  openPage(); await screen.findByText('Linen shirt');
  expect(screen.getByRole('link', { name: label('add') })).toHaveAttribute('href', '/dashboard/considering/import');
  fireEvent.keyDown(screen.getByRole('button', { name: label('menu') }), { key: 'Enter' });
  expect(await screen.findByRole('menuitem', { name: label('add') })).toHaveAttribute('href', '/dashboard/considering/import');
  fireEvent.click(screen.getByRole('menuitem', { name: label('passed') }));
  expect(await screen.findByText(label('emptyPassed'))).toBeInTheDocument();
});
it('keeps keyboard focus on the title menu after the phone Passed button goes away', async () => {
  openPage(); await screen.findByText('Linen shirt'); toggle();
  const [, phoneButton] = screen.getAllByRole('button', { name: label('passed') });
  phoneButton.focus(); fireEvent.click(phoneButton);
  expect(document.activeElement).toBe(screen.getByRole('button', { name: label('menu') }));
  expect(await screen.findByText('Linen shirt')).toBeInTheDocument();
});
it.each([['JPY', '29.50', '¥29.5'], ['JPY', '2950', '¥2,950'], ['USD', '29.50', '$29.50'], ['KWD', '29.50', 'KWD 29.50']])(
  'shows the stored %s price %s', async (currency, price, shown) => {
    Object.assign(saved[0], { currency, price });
    openPage(); await screen.findByText('Linen shirt');
    expect(screen.getByText((words) => words.replace(/\s/g, ' ') === shown)).toBeInTheDocument();
  });

it('names the link when the list cannot buy because of it', async () => {
  sessionStorage.setItem('wishlist-draft:shirt1', JSON.stringify({ id: 'd', notes: '', link: 'ftp://shop.example/a', base: { notes: '', link: '' } }));
  openPage(); await openPiece();
  fireEvent.click(button('bought'));
  expect(await screen.findByText(label('page.badLink'))).toBeInTheDocument();
  expect(writes()).toHaveLength(0);
  sessionStorage.clear();
});

it('buys nothing from the list while an unsaved note cannot be saved', async () => {
  sessionStorage.setItem('wishlist-draft:shirt1', JSON.stringify({ id: 'd', notes: 'Unsaved', link: '', base: { notes: '', link: '' } }));
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    if (options?.method === 'PATCH') return new Response(JSON.stringify({ detail: 'Broken' }), { status: 500 });
    if (String(url).includes('/items')) return new Response(JSON.stringify({ items: [], total: 7 }));
    return new Response(JSON.stringify(saved));
  });
  openPage(); await openPiece();
  fireEvent.click(button('bought'));
  expect(await screen.findByText(label('draftNotSaved'))).toBeInTheDocument();
  expect(writes().filter(([, options]) => options?.method === 'POST')).toHaveLength(0);
  sessionStorage.clear();
});
