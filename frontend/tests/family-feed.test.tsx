import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import FamilyFeedPage from '@/app/dashboard/family/feed/page';
import type { FamilyFeedEntry, FamilyOutfitRating } from '@/lib/hooks/use-family';
import type { Family } from '@/lib/types';
import { createQueryClient } from '@/lib/query-client';
import { toast } from 'sonner';

vi.mock('@/lib/feature-switches', () => ({ PAIRINGS_ENABLED: false, FAMILY_ENABLED: true }))

vi.mock('@/lib/hooks/use-user', () => ({
  useUserProfile: () => ({ data: { id: 'viewer' }, isPending: false, isError: false }),
}));
vi.mock('@/lib/hooks/use-translated-constants', () => ({
  useTypeLabel: () => (type: string) => type,
  useOccasionLabel: () => (occasion: string) => occasion,
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const family: Family = {
  id: 'family',
  name: 'Household',
  invite_code: 'code',
  pending_invites: [],
  created_at: '2026-01-01T00:00:00Z',
  members: [
    { id: 'viewer', display_name: 'Viewer Person', email: 'viewer@example.com', role: 'admin', created_at: '2026-01-01T00:00:00Z' },
    { id: 'member', display_name: 'Member Person', email: 'member@example.com', role: 'member', created_at: '2026-01-01T00:00:00Z' },
  ],
};

const feedUrl = '/api/v1/families/members/member/wears?page=1&page_size=20';
const ratingUrl = '/api/v1/families/outfits/outfit-one/rating';

function rating(userId: string, stars: number, comment: string, updatedAt: string): FamilyOutfitRating {
  return {
    id: `rating-${userId}`,
    user_id: userId,
    user_display_name: `${userId} name`,
    user_avatar_url: null,
    rating: stars,
    comment,
    created_at: '2026-12-01T00:00:00Z',
    updated_at: updatedAt,
  };
}

function wear(wearId: string, outfitId: string, date: string, ratings: FamilyOutfitRating[]): FamilyFeedEntry {
  return {
    wear_id: wearId,
    outfit_id: outfitId,
    local_date: date,
    name: null,
    occasion: 'casual',
    items: [{ id: `${wearId}-shirt`, type: 'shirt', name: null, thumbnail_url: null }],
    family_ratings: ratings,
    family_rating_average: ratings.length
      ? ratings.reduce((sum, entry) => sum + entry.rating, 0) / ratings.length
      : null,
  };
}

let entries: FamilyFeedEntry[];
let requests: ReturnType<typeof vi.fn>;
let removalFails: boolean;

function feedPage() {
  return { entries, total: entries.length, page: 1, page_size: 20, has_more: false };
}

beforeEach(() => {
  entries = [];
  removalFails = false;
  vi.mocked(toast.error).mockClear();
  requests = vi.fn(async (url: string, options: RequestInit = {}) => {
    if (url === '/api/v1/families/me') return Response.json(family);
    if (url === feedUrl) return Response.json(feedPage());
    if (url === ratingUrl && options.method === 'PUT') {
      const body = JSON.parse(String(options.body));
      const saved = rating('viewer', body.rating, body.comment, '2026-12-18T12:00:00Z');
      entries = entries.map((entry) =>
        entry.outfit_id === 'outfit-one'
          ? { ...entry, family_ratings: [saved, ...entry.family_ratings.filter((other) => other.user_id !== 'viewer')] }
          : entry
      );
      return Response.json(saved);
    }
    if (url === ratingUrl && options.method === 'DELETE') {
      if (removalFails) return Response.json({ detail: 'Server exploded' }, { status: 500 });
      entries = entries.map((entry) => ({
        ...entry,
        family_ratings: entry.family_ratings.filter((other) => other.user_id !== 'viewer'),
      }));
      return new Response(null, { status: 204 });
    }
    throw new Error(`Unexpected request: ${options.method ?? 'GET'} ${url}`);
  });
  vi.stubGlobal('fetch', requests);
});

afterEach(() => vi.unstubAllGlobals());

function mount(client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return render(
    <QueryClientProvider client={client}>
      <FamilyFeedPage />
    </QueryClientProvider>
  );
}

function requestedUrls() {
  return requests.mock.calls.map(([url]) => String(url));
}

it('lists one entry per wear from the family wear feed', async () => {
  entries = [
    wear('wear-late', 'outfit-one', '2026-12-12', []),
    wear('wear-middle', 'outfit-two', '2026-12-08', []),
    wear('wear-early', 'outfit-one', '2026-12-01', []),
  ];

  mount();

  await waitFor(() => expect(screen.getAllByTestId('family-wear')).toHaveLength(3));
  expect(screen.getAllByTestId('family-wear').map((card) => within(card).getByText(/2026/).textContent))
    .toEqual(['Dec 12, 2026', 'Dec 8, 2026', 'Dec 1, 2026']);
  expect(requestedUrls()).toContain(feedUrl);
  expect(requestedUrls().some((url) => url.startsWith('/api/v1/outfits'))).toBe(false);
});

it('rates through the family rating route and shows the newest rating per person', async () => {
  const older = rating('viewer', 2, 'old take', '2026-12-02T00:00:00Z');
  const other = rating('sibling', 4, 'sibling take', '2026-12-03T00:00:00Z');
  entries = [
    wear('wear-late', 'outfit-one', '2026-12-12', [other, older]),
    wear('wear-early', 'outfit-one', '2026-12-01', [other, older]),
  ];

  mount();

  const [firstCard] = await screen.findAllByTestId('family-wear');
  fireEvent.click(within(firstCard).getByRole('button', { name: 'edit' }));
  const form = within(firstCard);
  fireEvent.click(form.getAllByRole('button', { name: 'rateStars' })[4]);
  fireEvent.change(form.getByPlaceholderText('addComment'), { target: { value: 'new take' } });
  fireEvent.click(form.getByRole('button', { name: 'updateRating' }));

  await waitFor(() => expect(screen.queryByText(/old take/)).not.toBeInTheDocument());
  const ratingCall = requests.mock.calls.find(([url]) => url === ratingUrl);
  expect(ratingCall?.[1]?.method).toBe('PUT');
  expect(JSON.parse(String(ratingCall?.[1]?.body))).toEqual({ rating: 5, comment: 'new take' });
  for (const card of screen.getAllByTestId('family-wear')) {
    const rows = within(card).getAllByTestId('family-rating');
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringContaining('new take'),
      expect.stringContaining('sibling take'),
    ]);
  }
  expect(requestedUrls().some((url) => url.startsWith('/api/v1/outfits'))).toBe(false);
});

it('shows the empty state when the feed has no wears', async () => {
  mount();

  expect(await screen.findByText('feed.noOutfits.title')).toBeInTheDocument();
  expect(screen.queryByTestId('family-wear')).not.toBeInTheDocument();
});

it('removes only your own rating through the family rating route and refreshes the feed', async () => {
  const mine = rating('viewer', 2, 'my take', '2026-12-02T00:00:00Z');
  const other = rating('sibling', 4, 'sibling take', '2026-12-03T00:00:00Z');
  entries = [
    wear('wear-late', 'outfit-one', '2026-12-12', [other, mine]),
    wear('wear-early', 'outfit-one', '2026-12-01', [other, mine]),
  ];

  mount();

  const [firstCard] = await screen.findAllByTestId('family-wear');
  const removeButtons = within(firstCard).getAllByRole('button', { name: 'removeRating' });
  expect(removeButtons).toHaveLength(1);
  const [myRow, siblingRow] = [
    within(firstCard).getAllByTestId('family-rating').find((row) => row.textContent?.includes('my take')),
    within(firstCard).getAllByTestId('family-rating').find((row) => row.textContent?.includes('sibling take')),
  ];
  expect(within(myRow!).queryByRole('button', { name: 'removeRating' })).toBeInTheDocument();
  expect(within(siblingRow!).queryByRole('button', { name: 'removeRating' })).not.toBeInTheDocument();
  fireEvent.click(removeButtons[0]);

  await waitFor(() => expect(screen.queryByText(/my take/)).not.toBeInTheDocument());
  const removeCall = requests.mock.calls.find(([url]) => url === ratingUrl);
  expect(removeCall?.[1]?.method).toBe('DELETE');
  expect(requestedUrls().filter((url) => url === feedUrl).length).toBeGreaterThan(1);
  for (const card of screen.getAllByTestId('family-wear')) {
    expect(within(card).getAllByTestId('family-rating').map((row) => row.textContent)).toEqual([
      expect.stringContaining('sibling take'),
    ]);
    expect(within(card).queryByRole('button', { name: 'removeRating' })).not.toBeInTheDocument();
  }
  expect(requestedUrls().some((url) => url.startsWith('/api/v1/outfits'))).toBe(false);
});

it('shows one error toast when removing your rating fails', async () => {
  removalFails = true;
  const mine = rating('viewer', 2, 'my take', '2026-12-02T00:00:00Z');
  entries = [wear('wear-late', 'outfit-one', '2026-12-12', [mine])];

  mount(createQueryClient());

  const [card] = await screen.findAllByTestId('family-wear');
  fireEvent.click(within(card).getByRole('button', { name: 'removeRating' }));

  await waitFor(() => expect(toast.error).toHaveBeenCalled());
  await new Promise((resolve) => setTimeout(resolve, 0));
  expect(vi.mocked(toast.error).mock.calls).toEqual([['removeError']]);
  expect(within(card).getAllByTestId('family-rating')).toHaveLength(1);
});

it('closes the edit form when you remove your rating', async () => {
  const mine = rating('viewer', 2, 'my take', '2026-12-02T00:00:00Z');
  entries = [wear('wear-late', 'outfit-one', '2026-12-12', [mine])];

  mount();

  const [card] = await screen.findAllByTestId('family-wear');
  fireEvent.click(within(card).getByRole('button', { name: 'edit' }));
  expect(within(card).getByRole('button', { name: 'updateRating' })).toBeInTheDocument();
  fireEvent.click(within(card).getByRole('button', { name: 'removeRating' }));

  expect(await within(card).findByRole('button', { name: 'feed.rateOutfit' })).toBeInTheDocument();
  expect(within(card).queryByRole('button', { name: 'submitRating' })).not.toBeInTheDocument();
  expect(within(card).queryByPlaceholderText('addComment')).not.toBeInTheDocument();
});
