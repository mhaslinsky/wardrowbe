import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useSyncExternalStore } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import HistoryPage from '@/app/dashboard/history/page';
import OutfitsPage from '@/app/dashboard/outfits/page';
import { api } from '@/lib/api';

const address = vi.hoisted(() => {
  const listeners = new Set<() => void>();
  const state = {
    search: '',
    pushed: [] as string[],
    replaced: [] as string[],
    listen(listener: () => void) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    go(url: string) {
      state.search = url.split('?')[1] ?? '';
      listeners.forEach((listener) => listener());
    },
  };
  return state;
});

const router = vi.hoisted(() => ({ current: null as null | object }));
vi.mock('next/navigation', () => ({
  useRouter: () => router.current ??= ({
    push: (url: string) => { address.pushed.push(url); address.go(url); },
    replace: (url: string) => { address.replaced.push(url); },
  }),
  useSearchParams: () => new URLSearchParams(useSyncExternalStore(address.listen, () => address.search)),
}));
vi.mock('@/lib/api', () => ({ api: { get: vi.fn(), post: vi.fn() }, setAccessToken: vi.fn() }));

const piece = (id: string, type = 'shirt') => ({ id, name: id, type, thumbnail_url: `/photos/${id}.jpg`, image_url: `/photos/${id}.jpg` });
const outfit = (id: string, name: string, items = [piece('shirt')], extra = {}) => ({
  id, name, items, occasion: 'casual', source: 'manual', feedback: null, ...extra,
});
const worn = (id: string, date: string, look: ReturnType<typeof outfit>) => ({ wear_id: id, local_date: date, outfit: look });
const suggested = (id: string, date: string, items: string[] = []) => ({
  id, outfit_id: 'planned', suggested_for: date, occasion: 'casual', origin: 'scheduled', status: 'viewed',
  proposed_items: items.map((item_id, position) => ({ item_id, position, layer_type: null })),
});

let wears: ReturnType<typeof worn>[];
let wearsFail: boolean;
let suggestions: ReturnType<typeof suggested>[] | Error;
let cards: unknown[] | Error;

beforeEach(() => {
  address.search = 'month=2026-10';
  address.pushed = [];
  address.replaced = [];
  wears = [];
  wearsFail = false;
  suggestions = [];
  cards = [];
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    const from = options?.params?.date_from as string;
    const to = options?.params?.date_to as string;
    if (path === '/wears') {
      if (wearsFail) throw new Error('down');
      const found = wears.filter((wear) => wear.local_date >= from && wear.local_date <= to);
      return { wears: found, total: found.length, page: 1, has_more: false };
    }
    if (path === '/suggestions') {
      const reply = options?.params?.with_outfits ? cards : suggestions;
      if (reply instanceof Error) throw reply;
      return reply;
    }
    throw new Error(`Unexpected request: ${path}`);
  });
});

afterEach(() => {
  vi.mocked(api.get).mockReset();
  vi.useRealTimers();
  // Assigning undefined would store the word, which is not a zone.
  if (originalTz === undefined) delete process.env.TZ;
  else process.env.TZ = originalTz;
});

const originalTz = process.env.TZ;

function mount(page = <HistoryPage />) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  client.setQueryData(['user-profile'], { timezone: 'America/Los_Angeles' });
  return render(<QueryClientProvider client={client}>{page}</QueryClientProvider>);
}

// The translation mock answers with the key, so every counted day reads "outfitCount".
const dayButton = (date: number) => screen.getByRole('button', { name: new RegExp(`October ${date}(,|$)`) });
const space = () => document.querySelector('[data-month-space]') as HTMLElement;

it('shows an empty month with every day and no worn pieces', async () => {
  mount();
  expect(await screen.findByText('month.empty')).toBeInTheDocument();
  expect(screen.getAllByRole('button', { name: /October \d+/ })).toHaveLength(31);
  expect(screen.queryByText('mostWorn')).not.toBeInTheDocument();
});

it('counts clothes and shoes worn twice, without socks, underwear or accessories', async () => {
  const items = [piece('jeans', 'jeans'), piece('socks', 'socks'), piece('briefs', 'underwear'), piece('watch', 'watch'), piece('tee'), piece('belt-loop'), piece('coat', 'coat'), piece('boots', 'boots'), piece('tie', 'tie')];
  wears = [
    worn('one', '2026-10-14', outfit('a', 'First', [...items, piece('once')])),
    worn('two', '2026-10-15', outfit('b', 'Second', items)),
  ];
  mount();
  expect(await screen.findByText('mostWorn')).toBeInTheDocument();
  expect(within(space()).getAllByRole('link').map((link) => link.getAttribute('aria-label'))).toEqual(['jeans', 'tee', 'belt-loop', 'coat', 'boots']);
});

it('shows every outfit of a day, with a count on its picture', async () => {
  wears = [
    worn('one', '2026-10-15', outfit('a', 'Morning look', [], { selfie_photo: { medium_url: '/own.jpg' }, card_image_url: '/ai.jpg' })),
    worn('two', '2026-10-15', outfit('b', 'Evening look', [], { card_image_url: '/ai-two.jpg', feedback: { rating: 4 } })),
  ];
  mount();
  await waitFor(() => expect(dayButton(15)).toHaveTextContent('152'));
  expect(dayButton(15).querySelector('img')).toHaveAttribute('src', '/own.jpg');
  fireEvent.click(dayButton(15));
  expect(await screen.findByRole('link', { name: /Morning look/ })).toHaveAttribute('href', '/dashboard/outfits/a');
  const second = screen.getByRole('link', { name: /Evening look/ });
  expect(second.querySelector('img')).toHaveAttribute('src', '/ai-two.jpg');
  expect(within(second).getByRole('img', { name: 'ratedStars' })).toBeInTheDocument();
});

it('opens a day on a tap, closes it on the second, and keeps the space below the same height', async () => {
  wears = [worn('one', '2026-10-15', outfit('a', 'Blue look'))];
  mount();
  await waitFor(() => expect(dayButton(15).querySelector('img')).not.toBeNull());
  const closed = space().className;
  fireEvent.click(dayButton(15));
  expect(await screen.findByRole('link', { name: /Blue look/ })).toBeInTheDocument();
  expect(address.search).toBe('month=2026-10&day=2026-10-15');
  expect(dayButton(15)).toHaveAttribute('aria-pressed', 'true');
  expect(space().className).toBe(closed);
  expect(closed).toContain('h-[164px]');
  fireEvent.click(dayButton(15));
  expect(screen.queryByRole('link', { name: /Blue look/ })).not.toBeInTheDocument();
  expect(address.search).toBe('month=2026-10');
});

it('says nothing was logged on a bare day', async () => {
  mount();
  await screen.findByText('month.empty');
  fireEvent.click(dayButton(3));
  expect(await screen.findByText('month.nothing')).toBeInTheDocument();
});

it('moves between months by button and asks only for the month shown', async () => {
  mount();
  await screen.findByText('month.empty');
  fireEvent.click(screen.getByRole('button', { name: 'September' }));
  await waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('September'));
  expect(address.pushed).toEqual(['/dashboard/history?month=2026-09']);
  fireEvent.click(screen.getByRole('button', { name: 'month.next' }));
  await waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('October'));
  const asked = vi.mocked(api.get).mock.calls.map(([path, options]) => [path, options?.params?.date_from, options?.params?.date_to]);
  expect(new Set(asked.map(String))).toEqual(new Set([
    '/wears,2026-10-01,2026-10-31', '/suggestions,2026-10-01,2026-10-31',
    '/wears,2026-09-01,2026-09-30', '/suggestions,2026-09-01,2026-09-30',
  ]));
});

it('keeps a late evening wear on its own day and month', async () => {
  process.env.TZ = 'UTC';
  vi.useFakeTimers({ toFake: ['Date'] });
  // Already 1 November in UTC, still 31 October for the person.
  vi.setSystemTime(new Date('2026-11-01T06:30:00Z'));
  address.search = '';
  wears = [worn('late', '2026-10-31', outfit('a', 'Late look'))];
  mount();
  await waitFor(() => expect(dayButton(31).querySelector('img')).not.toBeNull());
  expect(dayButton(31)).toHaveAttribute('aria-current', 'date');
  expect(dayButton(30).querySelector('img')).toBeNull();
});

it('marks a planned day and lists each suggestion with its own pieces', async () => {
  suggestions = [suggested('one', '2026-10-15'), suggested('two', '2026-10-15')];
  cards = [
    { ...suggested('one', '2026-10-15'), outfit_rating: null, outfit: outfit('p', 'Planned look', [piece('red')]) },
    { ...suggested('two', '2026-10-15'), outfit_rating: null, outfit: outfit('p', 'Planned look', [piece('blue')]) },
  ];
  mount();
  await waitFor(() => expect(dayButton(15).querySelector('[data-mark="scheduled"]')).not.toBeNull());
  fireEvent.click(dayButton(15));
  const links = await screen.findAllByRole('link', { name: /Planned look/ });
  expect(links.map((link) => link.querySelector('img')?.getAttribute('src'))).toEqual(['/photos/red.jpg', '/photos/blue.jpg']);
  expect(links[0]).toHaveTextContent('legendScheduled');
});

it('keeps the wears when suggestions fail and never says nothing was logged', async () => {
  suggestions = new Error('down');
  cards = new Error('down');
  wears = [worn('one', '2026-10-15', outfit('a', 'Worn look'))];
  mount();
  await waitFor(() => expect(dayButton(15).querySelector('img')).not.toBeNull());
  fireEvent.click(dayButton(15));
  expect(await screen.findByRole('link', { name: /Worn look/ })).toBeInTheDocument();
  expect(screen.getByRole('alert')).toHaveTextContent('suggestedError');
  fireEvent.click(dayButton(3));
  await screen.findByRole('alert');
  expect(screen.queryByText('month.nothing')).not.toBeInTheDocument();
});

it('leads the old calendar address to History', async () => {
  address.search = 'view=calendar&month=2026-09';
  mount(<OutfitsPage />);
  await waitFor(() => expect(address.replaced).toEqual(['/dashboard/history?month=2026-09']));
  expect(api.get).not.toHaveBeenCalled();
});

it('titles an outfit without a name the way the outfit cards do', async () => {
  wears = [worn('one', '2026-10-15', outfit('a', '', [], { reasoning: 'Warm layers for rain' }))];
  mount();
  await waitFor(() => expect(dayButton(15)).toHaveAccessibleName(/outfitCount/));
  fireEvent.click(dayButton(15));
  expect(await screen.findByRole('link', { name: /Warm layers for rain/ })).toBeInTheDocument();
});

it.each(['automatic', 'preview'])('shows a planned day as its pieces, not the outfit’s stored %s picture', async (choice) => {
  suggestions = [suggested('one', '2026-10-15')];
  const look = outfit('p', 'Planned look', [piece('red')], {
    card_image_choice: choice, card_image_url: '/stored.jpg', selfie_photo: { medium_url: '/own.jpg' },
  });
  cards = [{ ...suggested('one', '2026-10-15'), outfit_rating: null, outfit: look }];
  mount();
  await screen.findByText('month.empty');
  fireEvent.click(dayButton(15));
  const link = await screen.findByRole('link', { name: /Planned look/ });
  expect(Array.from(link.querySelectorAll('img'), (image) => image.getAttribute('src'))).toEqual(['/photos/red.jpg']);
});

it('keeps head and feet of a drawn picture in the small tiles', async () => {
  wears = [worn('one', '2026-10-15', outfit('a', 'Drawn look', [], { card_image_choice: 'preview', card_image_url: '/ai.jpg' }))];
  mount();
  await waitFor(() => expect(dayButton(15).querySelector('img')).toHaveAttribute('src', '/ai.jpg'));
  const picture = dayButton(15).querySelector('img')!;
  expect(picture).not.toHaveClass('object-top');
  expect(Number(picture.parentElement!.style.aspectRatio)).toBeCloseTo(2 / 3);
});

it('shows an error when the wears cannot be loaded', async () => {
  wearsFail = true;
  mount();
  expect(await screen.findByRole('alert')).toHaveTextContent('wornError');
  expect(screen.queryByText('month.empty')).not.toBeInTheDocument();
});

it('keeps the day’s wears when only its cards fail', async () => {
  wears = [worn('one', '2026-10-15', outfit('a', 'Worn look'))];
  cards = new Error('down');
  mount();
  await waitFor(() => expect(dayButton(15).querySelector('img')).not.toBeNull());
  fireEvent.click(dayButton(15));
  expect(await screen.findByRole('link', { name: /Worn look/ })).toBeInTheDocument();
  expect(screen.getByRole('alert')).toHaveTextContent('suggestedError');
});

it('lists a wear and then a suggestion still planned for the same day', async () => {
  wears = [worn('one', '2026-10-15', outfit('a', 'Worn look'))];
  cards = [{ ...suggested('one', '2026-10-15'), outfit_rating: null, outfit: outfit('p', 'Planned look') }];
  mount();
  await waitFor(() => expect(dayButton(15).querySelector('img')).not.toBeNull());
  fireEvent.click(dayButton(15));
  await screen.findByRole('link', { name: /Planned look/ });
  expect(within(space()).getAllByRole('link').map((link) => link.getAttribute('href'))).toEqual([
    '/dashboard/outfits/a', '/dashboard/outfits/p',
  ]);
});

it('lists the same outfit twice when it was worn twice that day', async () => {
  const look = outfit('a', 'Twice look');
  wears = [worn('one', '2026-10-15', look), worn('two', '2026-10-15', look)];
  mount();
  await waitFor(() => expect(dayButton(15)).toHaveTextContent('152'));
  fireEvent.click(dayButton(15));
  expect(await screen.findAllByRole('link', { name: /Twice look/ })).toHaveLength(2);
});

it('shows every main piece of a planned day, and leaves the small ones out', async () => {
  const items = [piece('coat', 'coat'), piece('tee'), piece('jeans', 'jeans'), piece('boots', 'boots'), piece('knit', 'sweater'), piece('socks', 'socks')];
  cards = [{ ...suggested('one', '2026-10-15'), outfit_rating: null, outfit: outfit('p', 'Planned look', items) }];
  suggestions = [suggested('one', '2026-10-15')];
  mount();
  await screen.findByText('month.empty');
  fireEvent.click(dayButton(15));
  const link = await screen.findByRole('link', { name: /Planned look/ });
  expect(Array.from(link.querySelectorAll('img'), (image) => image.getAttribute('src')).sort())
    .toEqual(['/photos/boots.jpg', '/photos/coat.jpg', '/photos/jeans.jpg', '/photos/knit.jpg', '/photos/tee.jpg']);
});

it('gives a day photo the class that fits it whole on wide screens', async () => {
  wears = [worn('one', '2026-10-15', outfit('a', 'Photo look', [], { selfie_photo: { medium_url: '/own.jpg' } }))];
  mount();
  await waitFor(() => expect(dayButton(15).querySelector('img')).toHaveClass('md:object-contain'));
});
