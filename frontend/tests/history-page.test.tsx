import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { HistoryList } from '@/components/look/month/history-list';
import { api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import type { HistoryOutfit, HistoryWear } from '@/lib/hooks/use-history';

vi.mock('next-auth/react', () => ({ useSession: () => ({ status: 'authenticated', data: null }) }));
vi.mock('@/components/outfit-preview', () => ({ OutfitPreview: () => null }));
vi.mock('@/lib/hooks/use-translated-constants', () => ({ useTypeLabel: () => (type: string) => type }));

const endpoint = '/api/v1/outfit-records';
const wear = (id: string, date: string): HistoryWear => ({
  id, local_date: date, note: null, photos: [], items: [],
});

let outfits: HistoryOutfit[];
let washed: boolean;
let requests: ReturnType<typeof vi.fn>;

beforeEach(() => {
  outfits = [{
    id: 'outfit-one', name: 'Blue outfit', rating: 3,
    wears: [wear('wear-early', '2026-12-01'), wear('wear-late', '2026-12-12')],
  }];
  washed = false;
  requests = vi.fn(async (url: string, options: RequestInit) => {
    if (url.startsWith(endpoint + '?')) return Response.json({ outfits, has_more: false });
    if (url === '/api/v1/outfit-records/outfit-one') {
      return Response.json({ rating: outfits[0].rating });
    }
    if (url === '/api/v1/outfits/outfit-one/rating' && options.method === 'PUT') {
      outfits[0].rating = JSON.parse(String(options.body)).rating;
      return Response.json({ id: 'outfit-one', rating: outfits[0].rating });
    }
    if (url === '/api/v1/outfits/outfit-one/feedback' && options.method === 'POST') {
      const body = JSON.parse(String(options.body));
      outfits[0].wears.find((one) => one.id === body.wear_id)!.note = body.comment;
      return Response.json({ outfit_id: 'outfit-one' });
    }
    const undo = /^\/api\/v1\/wears\/([^/]+)\/undo$/.exec(url);
    if (undo && options.method === 'POST') {
      const body = JSON.parse(String(options.body));
      if (washed && body.washed_item_ids === undefined) {
        return Response.json({
          detail: { error_code: 'WASH_SINCE_WEAR', items: [{ id: 'shirt', name: 'Blue shirt' }] },
        }, { status: 409 });
      }
      outfits[0].wears = outfits[0].wears.filter((entry) => entry.id !== undo[1]);
      return Response.json({ learning_stale: false });
    }
    throw new Error(`Unexpected request: ${url}`);
  });
  vi.stubGlobal('fetch', requests);
});

afterEach(() => vi.unstubAllGlobals());

function OutfitRatingRead() {
  const { data } = useQuery({
    queryKey: queryKeys.outfit('outfit-one'),
    queryFn: () => api.get<{ rating: number }>('/outfit-records/outfit-one'),
  });
  return <output aria-label="Outfit rating">{data?.rating}</output>;
}

function mount(showOutfitRating = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <HistoryList />
      {showOutfitRating && <OutfitRatingRead />}
    </QueryClientProvider>,
  );
}

it('shows one row per wear, newest first, including a later page of records', async () => {
  const first = outfits[0];
  const second = { ...first, id: 'outfit-two', wears: [wear('wear-middle', '2026-12-05')] };
  requests.mockImplementation(async (url: string) => {
    const page = new URL(url, 'http://localhost').searchParams.get('page');
    if (page === '1') return Response.json({ outfits: [first], has_more: true });
    if (page === '2') return Response.json({ outfits: [second], has_more: false });
    throw new Error(`Unexpected page: ${page}`);
  });
  mount();
  const rows = await screen.findAllByRole('listitem');
  expect(rows.map((row) => row.querySelector('time')?.dateTime)).toEqual([
    '2026-12-12', '2026-12-05', '2026-12-01',
  ]);
});

it('undoes the selected wear and keeps the other wear of the same outfit', async () => {
  mount();
  const rows = await screen.findAllByRole('listitem');
  fireEvent.click(within(rows[1]).getByRole('button', { name: 'undo' }));
  await waitFor(() => expect(screen.getAllByRole('listitem')).toHaveLength(1));
  expect(screen.getByRole('listitem').querySelector('time')).toHaveAttribute('datetime', '2026-12-12');
  expect(requests).toHaveBeenCalledWith('/api/v1/wears/wear-early/undo', expect.objectContaining({ method: 'POST' }));
});

it('retries undo for the same wear with the chosen washed items', async () => {
  washed = true;
  mount();
  const rows = await screen.findAllByRole('listitem');
  fireEvent.click(within(rows[0]).getByRole('button', { name: 'undo' }));
  const dialog = await screen.findByRole('dialog', { name: 'washedSince' });
  fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Blue shirt' }));
  fireEvent.click(within(dialog).getByRole('button', { name: 'confirm' }));
  await waitFor(() => expect(dialog).not.toBeInTheDocument());
  expect(requests).toHaveBeenCalledWith('/api/v1/wears/wear-late/undo', expect.objectContaining({
    method: 'POST', body: JSON.stringify({ washed_item_ids: [] }),
  }));
});

it('saves the outfit rating from a wear and refreshes the shared outfit query', async () => {
  mount(true);
  const rows = await screen.findAllByRole('listitem');
  await waitFor(() => expect(screen.getByLabelText('Outfit rating')).toHaveTextContent('3'));
  fireEvent.click(within(rows[0]).getByRole('button', { name: 'rate' }));
  fireEvent.click(within(screen.getByRole('dialog')).getAllByRole('button', { name: 'rateStars' })[4]);
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'save' }));
  await waitFor(() => expect(screen.getByLabelText('Outfit rating')).toHaveTextContent('5'));
  expect(requests).toHaveBeenCalledWith('/api/v1/outfits/outfit-one/rating', expect.objectContaining({
    method: 'PUT', body: JSON.stringify({ rating: 5 }),
  }));
});

it('changes the note of the day it was opened from', async () => {
  outfits[0].wears[0].note = 'Too warm';
  mount();
  const rows = await screen.findAllByRole('listitem');
  const row = rows.find((one) => one.textContent?.includes('Too warm')) ?? rows[1];
  fireEvent.click(within(row).getByRole('button', { name: 'rate' }));
  const dialog = within(screen.getByRole('dialog'));
  expect(dialog.getByRole('textbox')).toHaveValue('Too warm');
  fireEvent.change(dialog.getByRole('textbox'), { target: { value: 'Just right' } });
  let release = () => {};
  const held = new Promise<void>((resolve) => { release = resolve; });
  const answer = requests.getMockImplementation() as (url: string, options: RequestInit) => Promise<Response>;
  let refreshing = false;
  requests.mockImplementation(async (url: string, options: RequestInit) => {
    if (url.startsWith(endpoint + '?')) { refreshing = true; await held; }
    return answer(url, options);
  });
  fireEvent.click(dialog.getByRole('button', { name: 'save' }));
  await waitFor(() => expect(requests).toHaveBeenCalledWith('/api/v1/outfits/outfit-one/feedback', expect.objectContaining({
    method: 'POST', body: JSON.stringify({ wear_id: outfits[0].wears[0].id, comment: 'Just right' }),
  })));
  await waitFor(() => expect(refreshing).toBe(true));
  await act(async () => {});
  expect(screen.getByRole('dialog')).toBeInTheDocument();
  release();
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  const again = (await screen.findAllByRole('listitem')).find((one) => one.textContent?.includes('Just right'))!;
  fireEvent.click(within(again).getByRole('button', { name: 'rate' }));
  expect(within(screen.getByRole('dialog')).getByRole('textbox')).toHaveValue('Just right');
});

it('shows the photo for the wear it belongs to', async () => {
  outfits[0].wears[0].photos = [{ urls: { image_url: '/wear-photo.jpg' } }];
  mount();
  const rows = await screen.findAllByRole('listitem');
  expect(within(rows[0]).queryByAltText('outfitPicture')).not.toBeInTheDocument();
  expect(within(rows[1]).getByAltText('outfitPicture')).toHaveAttribute('src', '/wear-photo.jpg');
});

it('shows the empty state when records have no wears', async () => {
  outfits[0].wears = [];
  mount();
  expect(await screen.findByRole('heading', { name: 'empty.title' })).toBeVisible();
  expect(screen.queryByRole('listitem')).not.toBeInTheDocument();
});
