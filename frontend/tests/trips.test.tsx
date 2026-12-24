import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import * as intl from 'next-intl';
import tripMessages from '@/messages/en/trips.json';
import navMessages from '@/messages/en/nav.json';
import commonMessages from '@/messages/en/common.json';
import constantMessages from '@/messages/en/constants.json';
import TripsPage from '@/app/dashboard/trips/page';
import { useTrips, type Trip } from '@/lib/hooks/use-trips';
import { queryKeys } from '@/lib/hooks/query-keys';
import { createQueryClient } from '@/lib/query-client';
import { formatShortDate } from '@/lib/utils';
import { sessionMock, translationMock } from './setup';

const trip: Trip = {
  id: 'trip1', destination: 'Paris', start_date: '2026-11-01', end_date: '2026-11-04', occasions: ['casual'],
  days: [1, 2, 3, 4].map((day) => ({
    date: `2026-11-0${day}`, outfit_id: `outfit${day}`,
    weather_source: day === 4 ? 'climate' : 'forecast', low: 10, high: 18,
  })),
  packing: [{ item_id: 'shoes', name: 'Boots', count: 1, days_worn: 4 },
    { item_id: 'shirt', name: null, count: 1, days_worn: 1 }],
};
// A trip planned before the outfit merge also carries the old copy's ID.
Object.assign(trip.days[0], { legacy_outfit_id: 'old-copy' });
let client: ReturnType<typeof createQueryClient>;
let saved: Trip[];
let failure: { status: number; detail: unknown } | undefined;
beforeEach(() => {
  translationMock.includeNamespace = true;
  sessionMock.status = 'authenticated';
  sessionMock.data = { accessToken: 'trip-token', expires: '2099-01-01', user: { email: 'trip@example.test' } };
  client = createQueryClient();
  client.setDefaultOptions({ queries: { retry: false } });
  saved = [];
  failure = undefined;
  vi.stubGlobal('confirm', vi.fn(() => true));
  vi.mocked(fetch).mockReset();
  vi.mocked(fetch).mockImplementation(async (_url, options) => {
    if (failure) return new Response(JSON.stringify({ detail: failure.detail }), { status: failure.status });
    if (options?.method === 'POST') {
      saved = [trip];
      return new Response(JSON.stringify(trip), { status: 201 });
    }
    if (options?.method === 'DELETE') {
      saved = [];
      return new Response(null, { status: 204 });
    }
    return new Response(JSON.stringify(saved));
  });
});
afterEach(() => {
  client.clear();
  translationMock.includeNamespace = false;
  sessionMock.data = null;
  sessionMock.status = 'unauthenticated';
  vi.unstubAllGlobals();
});
function wrapper({ children }: { children: React.ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
async function openPage() {
  render(<TripsPage />, { wrapper });
  await waitFor(() => expect(client.getQueryState(['trips', 'trip@example.test'])?.status).toBe('success'));
}
function fill() {
  for (const [label, value] of [['destination', ' Paris '], ['departure', '2026-11-01'], ['return', '2026-11-04']]) {
    fireEvent.change(screen.getByLabelText(`trips.${label}`), { target: { value } });
  }
}
function submit() { fireEvent.submit(screen.getByRole('button', { name: 'trips.plan' }).closest('form')!); }
function writes(method: string) { return vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method === method); }

it('shows a day without an outfit as text, not a link', async () => {
  saved = [{ ...trip, days: [{ ...trip.days[0], outfit_id: undefined }, trip.days[1]] }];
  await openPage();
  expect(await screen.findByText(/trips\.noOutfit/)).toBeVisible();
  expect(screen.queryByRole('link', { name: formatShortDate('2026-11-01', 'en') })).toBeNull();
  expect(screen.getByRole('link', { name: formatShortDate('2026-11-02', 'en') })).toBeVisible();
});

it('plans four days, links each outfit, lists each packing item once, and resets the form', async () => {
  await openPage();
  expect(screen.getByText('trips.empty')).toBeVisible();
  fill(); submit();
  expect(await screen.findByRole('heading', { name: 'Paris' })).toBeVisible();
  expect(writes('POST')[0][0]).toBe('/api/v1/trips');
  expect(JSON.parse(writes('POST')[0][1]!.body as string)).toEqual({
    destination: 'Paris', start_date: '2026-11-01', end_date: '2026-11-04', occasions: ['casual'],
  });
  for (const day of trip.days) expect(screen.getByRole('link', { name: formatShortDate(day.date, 'en') })).toHaveAttribute('href', `/dashboard/outfits/${day.outfit_id}`);
  expect(screen.getAllByRole('link', { name: 'Boots' })).toHaveLength(1);
  expect(screen.getByRole('link', { name: 'trips.unnamed' })).toHaveAttribute('href', '/dashboard/wardrobe?item=shirt');
  expect(screen.getAllByText(/trips.quantity/)).toHaveLength(2);
  expect(screen.getByText(/trips.climate/)).toBeVisible();
  expect(screen.getAllByText(/trips.forecast/)).toHaveLength(3);
  expect(screen.getByLabelText('trips.destination')).toHaveValue('');
});

it('loads saved trips and cancels or confirms deletion', async () => {
  saved = [trip];
  await openPage();
  vi.mocked(confirm).mockReturnValueOnce(false);
  fireEvent.click(screen.getByRole('button', { name: 'common.delete' }));
  expect(writes('DELETE')).toHaveLength(0);
  fireEvent.click(screen.getByRole('button', { name: 'common.delete' }));
  expect(confirm).toHaveBeenCalledWith('trips.deleteConfirm');
  await screen.findByText('trips.empty');
  expect(writes('DELETE')[0][0]).toBe('/api/v1/trips/trip1');
  expect(screen.queryByRole('heading', { name: 'Paris' })).not.toBeInTheDocument();
});

it.each([
  [409, 'Trip dates overlap', 'overlap'], [422, [{ msg: 'Invalid date' }], 'validation'],
  [503, 'Trip weather unavailable', 'weatherUnavailable'], [503, 'AI planning is disabled', 'aiDisabled'],
  [503, 'Trip planning unavailable', 'unavailable'], [429, 'Limit', 'rateLimit'],
])('shows a translated %s planning error and clears it on editing', async (status, detail, key) => {
  await openPage(); fill();
  failure = { status: status as number, detail };
  submit();
  expect(await screen.findByRole('alert')).toHaveTextContent(`trips.${key}`);
  fireEvent.change(screen.getByLabelText('trips.destination'), { target: { value: 'London' } });
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
});

it.each(['', ' ', 'missing-date', 'too-long', 'reversed'])('rejects invalid input (%s) without calling plan', async (kind) => {
  await openPage(); fill();
  if (kind === '' || kind === ' ') fireEvent.change(screen.getByLabelText('trips.destination'), { target: { value: kind } });
  else fireEvent.change(screen.getByLabelText('trips.return'), {
    target: { value: kind === 'missing-date' ? '' : kind === 'too-long' ? '2026-11-15' : '2026-10-31' },
  });
  submit();
  expect(screen.getByRole('alert')).toHaveTextContent('trips.validation');
  expect(writes('POST')).toHaveLength(0);
});

it('retains a trip after failed deletion and allows retry', async () => {
  saved = [trip]; await openPage();
  failure = { status: 503, detail: 'Trip planning unavailable' };
  fireEvent.click(screen.getByRole('button', { name: 'common.delete' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('trips.deleteFailed');
  expect(screen.getByRole('heading', { name: 'Paris' })).toBeVisible();
  failure = undefined;
  fireEvent.click(screen.getByRole('button', { name: 'common.delete' }));
  await screen.findByText('trips.empty');
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
});

it('shows a list error rather than an empty result', async () => {
  failure = { status: 422, detail: 'Invalid request' };
  render(<TripsPage />, { wrapper });
  expect(await screen.findByRole('alert')).toHaveTextContent('trips.loadFailed');
  expect(screen.queryByText('trips.empty')).not.toBeInTheDocument();
});

it('waits for session resolution and sends its token', async () => {
  sessionMock.status = 'loading';
  const { result, rerender } = renderHook(() => useTrips(), { wrapper });
  expect(result.current.trips.fetchStatus).toBe('idle');
  expect(fetch).not.toHaveBeenCalled();
  sessionMock.status = 'authenticated'; rerender();
  await waitFor(() => expect(result.current.trips.isSuccess).toBe(true));
  expect(fetch).toHaveBeenCalledWith('/api/v1/trips', expect.objectContaining({
    headers: expect.objectContaining({ Authorization: 'Bearer trip-token' }),
  }));
});

it('refreshes trips, calendar and outfit caches after both writes', async () => {
  const invalidate = vi.spyOn(client, 'invalidateQueries');
  const { result } = renderHook(() => useTrips(), { wrapper });
  await waitFor(() => expect(result.current.trips.isSuccess).toBe(true));
  await act(async () => { await result.current.plan.mutateAsync(trip); });
  await act(async () => { await result.current.remove.mutateAsync(trip.id); });
  for (const prefix of ['trips', 'outfits', 'pendingOutfits']) {
    expect(invalidate.mock.calls.filter(([filter]) => filter?.queryKey?.[0] === prefix)).toHaveLength(2);
  }
});

it.each([1, 14])('accepts a valid %i-day trip', async (days) => {
  await openPage(); fill();
  const end = '2026-11-' + String(days).padStart(2, '0');
  fireEvent.change(screen.getByLabelText('trips.return'), { target: { value: end } });
  submit();
  await screen.findByRole('heading', { name: 'Paris' });
  expect(writes('POST')).toHaveLength(1);
  expect(writes('POST')[0][0]).toBe('/api/v1/trips');
  expect(JSON.parse(writes('POST')[0][1]!.body as string)).toMatchObject({ start_date: '2026-11-01', end_date: end });
});

it('rejects a 15-day trip before POST', async () => {
  await openPage(); fill();
  fireEvent.change(screen.getByLabelText('trips.return'), { target: { value: '2026-11-15' } });
  submit();
  expect(screen.getByRole('alert')).toHaveTextContent('trips.validation');
  expect(writes('POST')).toHaveLength(0);
});

async function withEnglish(check: () => Promise<void>) {
  const realIntl = await vi.importActual<typeof intl>('next-intl');
  const messages = { trips: tripMessages, nav: navMessages, common: commonMessages, constants: constantMessages };
  const translation = vi.spyOn(intl, 'useTranslations').mockImplementation(((namespace: 'trips' | 'nav' | 'common' | 'constants') =>
    realIntl.createTranslator({ locale: 'en', messages, namespace })) as typeof intl.useTranslations);
  try { await check(); } finally { translation.mockRestore(); }
}

it('says how many to pack only when it is more than one', () => withEnglish(async () => {
  saved = [{ ...trip, packing: [
    { item_id: 'one', name: 'Shirt', count: 1, days_worn: 1 },
    { item_id: 'two', name: 'Jeans', count: 1, days_worn: 2 },
    { item_id: 'three', name: 'Boots', count: 2, days_worn: 3 },
  ] }];
  await openPage();
  expect(screen.getByText('Worn 1 day')).toBeVisible();
  expect(screen.getByText('Worn 2 days')).toBeVisible();
  expect(screen.getByText('Pack 2 · worn 3 days')).toBeVisible();
}));

it.each([['fahrenheit', '50 to 64 °F'], ['celsius', '10 to 18 °C']])('shows trip temperatures in %s when that is the chosen unit', (unit, shown) => withEnglish(async () => {
  saved = [trip];
  const respond = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (url, options) =>
    String(url).endsWith('/users/me/preferences') ? new Response(JSON.stringify({ temperature_unit: unit })) : respond(url, options));
  await openPage();
  await waitFor(() => expect(client.getQueryState(queryKeys.preferences)?.status).toBe('success'));
  expect(await screen.findAllByText(shown)).toHaveLength(trip.days.length);
}));

it('shows a later planning error after a failed delete', async () => {
  saved = [trip]; await openPage();
  failure = { status: 503, detail: 'Trip planning unavailable' };
  fireEvent.click(screen.getByRole('button', { name: 'common.delete' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('trips.deleteFailed');
  fill();
  failure = { status: 409, detail: 'Trip dates overlap' };
  submit();
  expect(await screen.findByRole('alert')).toHaveTextContent('trips.overlap');
  expect(screen.getByRole('alert')).not.toHaveTextContent('trips.deleteFailed');
});

it('repeats the chosen occasions in the order they are listed', async () => {
  await openPage(); fill();
  const occasion = (name: string) => screen.getByRole('button', { name: `constants.occasions.${name}` });
  fireEvent.click(occasion('date'));
  fireEvent.click(occasion('work'));
  fireEvent.click(occasion('casual'));
  expect(occasion('casual')).toHaveAttribute('aria-pressed', 'false');
  submit();
  await screen.findByRole('heading', { name: 'Paris' });
  expect(JSON.parse(writes('POST')[0][1]!.body as string).occasions).toEqual(['work', 'date']);
  expect(occasion('casual')).toHaveAttribute('aria-pressed', 'true');
});

it('rejects a trip without an occasion and clears that error on choosing one', async () => {
  await openPage(); fill();
  fireEvent.click(screen.getByRole('button', { name: 'constants.occasions.casual' }));
  submit();
  expect(screen.getByRole('alert')).toHaveTextContent('trips.validation');
  expect(writes('POST')).toHaveLength(0);
  fireEvent.click(screen.getByRole('button', { name: 'constants.occasions.work' }));
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
});

it('reads each outfit once, when its trip comes near the screen, and shows its pictures', async () => {
  let arrive!: IntersectionObserverCallback;
  vi.stubGlobal('IntersectionObserver', vi.fn(function (callback: IntersectionObserverCallback) {
    return {
      // Links watch for their own arrival too, to fetch their page early.
      observe: (target: Element) => { if (target.tagName === 'SECTION') arrive = callback; },
      unobserve: vi.fn(),
      disconnect: vi.fn(),
    };
  }));
  const outfitReads = () => vi.mocked(fetch).mock.calls.map(([url]) => String(url)).filter((url) => url.includes('/outfits/'));
  saved = [{ ...trip, days: [trip.days[0], { ...trip.days[1], outfit_id: 'outfit1' }, trip.days[2]] }];
  const respond = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    if (String(url).endsWith('/outfits/outfit1')) {
      return new Response(JSON.stringify({ id: 'outfit1', items: [{ id: 'shoes', type: 'boots', name: 'Boots', thumbnail_url: '/boots.png' }] }));
    }
    if (/\/(outfits|items)\//.test(String(url))) return new Response(JSON.stringify({ detail: 'Gone' }), { status: 404 });
    return respond(url, options);
  });
  await openPage();
  const boots = await screen.findByRole('link', { name: 'Boots' });
  expect(outfitReads()).toHaveLength(0);
  act(() => arrive([{ isIntersecting: true } as IntersectionObserverEntry], {} as IntersectionObserver));
  await waitFor(() => expect(boots.closest('li')!.querySelector('img')).not.toBeNull());
  expect(outfitReads().sort()).toEqual(['/api/v1/outfits/outfit1', '/api/v1/outfits/outfit3']);
  expect(screen.getByRole('link', { name: formatShortDate('2026-11-02', 'en') }).closest('li')!.querySelector('img')).not.toBeNull();
  expect(screen.getByRole('link', { name: formatShortDate('2026-11-03', 'en') })).toHaveAttribute('href', '/dashboard/outfits/outfit3');
});

/** Answers chosen reads, and leaves the rest to the usual answers. */
function answer(reply: (url: string) => object | number | undefined | Promise<object>) {
  const respond = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    const body = await reply(String(url));
    if (typeof body === 'number') return new Response(JSON.stringify({ detail: 'Gone' }), { status: body });
    return body ? new Response(JSON.stringify(body)) : respond(url, options);
  });
}
/** Holds the screen's arrival until the returned function is called. */
function screenArrival() {
  let arrive!: IntersectionObserverCallback;
  vi.stubGlobal('IntersectionObserver', vi.fn(function (callback: IntersectionObserverCallback) {
    return {
      observe: (target: Element) => { if (target.tagName === 'SECTION') arrive = callback; },
      unobserve: vi.fn(),
      disconnect: vi.fn(),
    };
  }));
  return () => act(() => arrive([{ isIntersecting: true } as IntersectionObserverEntry], {} as IntersectionObserver));
}
const piece = (id: string) => ({ id, type: id, name: id, thumbnail_url: `/${id}.png` });
const dayOf = (name: string) => screen.getByRole('link', { name }).closest('li')!;
/** The picture's own address, out of the optimizer's when the test renderer adds one. */
function pictureOf(name: string) {
  const source = dayOf(name).querySelector('img')?.getAttribute('src');
  return source ? new URL(source, 'http://app').searchParams.get('url') ?? source : null;
}
const readsOf = (part: string) => vi.mocked(fetch).mock.calls.map(([url]) => String(url)).filter((url) => url.includes(part)).sort();
const twoDayTrip: Trip = {
  ...trip,
  days: [trip.days[0], trip.days[1]],
  packing: ['shoes', 'socks', 'coat'].map((id) => ({ item_id: id, name: id, count: 1, days_worn: 1 })),
};
const firstDay = formatShortDate('2026-11-01', 'en');

it('pictures a packed piece that no day outfit holds from the piece itself', async () => {
  const arrive = screenArrival();
  saved = [twoDayTrip];
  // The second day's outfit was deleted, and the first holds only the shoes.
  answer((url) => {
    if (url.endsWith('/outfits/outfit1')) return { id: 'outfit1', items: [piece('shoes')] };
    if (url.includes('/outfits/')) return 404;
    if (url.includes('/items/')) return piece(url.split('/').pop()!);
    return undefined;
  });
  await openPage();
  arrive();
  await waitFor(() => expect(['shoes', 'socks', 'coat'].map(pictureOf)).toEqual(['/shoes.png', '/socks.png', '/coat.png']));
  expect(readsOf('/items/')).toEqual(['/api/v1/items/coat', '/api/v1/items/socks']);
});

it('leaves a deleted piece without a picture, still named and linked', async () => {
  const arrive = screenArrival();
  saved = [twoDayTrip];
  answer((url) => {
    if (url.includes('/outfits/')) return { id: url.split('/').pop(), items: [piece('shoes')] };
    return url.includes('/items/') ? 404 : undefined;
  });
  await openPage();
  arrive();
  await waitFor(() => expect(client.getQueryState(queryKeys.item('socks'))?.status).toBe('error'));
  expect(pictureOf('socks')).toBeNull();
  expect(screen.getByRole('link', { name: 'socks' })).toHaveAttribute('href', '/dashboard/wardrobe?item=socks');
});

it('drops the pictures of an outfit and a piece that have since been deleted', async () => {
  const arrive = screenArrival();
  saved = [twoDayTrip];
  let deleted = false;
  answer((url) => {
    if (url.includes('/outfits/')) return deleted ? 404 : { id: url.split('/').pop(), items: [piece('shoes')] };
    if (url.includes('/items/')) return deleted ? 404 : piece(url.split('/').pop()!);
    return undefined;
  });
  await openPage();
  arrive();
  await waitFor(() => expect(['shoes', 'socks', firstDay].map(pictureOf)).toEqual(['/shoes.png', '/socks.png', '/shoes.png']));
  deleted = true;
  await act(async () => {
    await client.refetchQueries({ queryKey: queryKeys.outfit('outfit1') });
    await client.refetchQueries({ queryKey: queryKeys.outfit('outfit2') });
    await client.refetchQueries({ queryKey: queryKeys.item('socks') });
  });
  await waitFor(() => expect(['shoes', 'socks', firstDay].map(pictureOf)).toEqual([null, null, null]));
});

it("shows a day's pieces, not a photo of the outfit from another date", async () => {
  const arrive = screenArrival();
  saved = [twoDayTrip];
  answer((url) => url.includes('/outfits/')
    ? { id: url.split('/').pop(), items: [piece('shoes')], card_image_url: '/another-day.jpg', selfie_photo: { image_url: '/selfie.jpg' } }
    : url.includes('/items/') ? piece(url.split('/').pop()!) : undefined);
  await openPage();
  arrive();
  await waitFor(() => expect(pictureOf(firstDay)).toBe('/shoes.png'));
});

it('shows no temperature until the unit is known', () => withEnglish(async () => {
  saved = [twoDayTrip];
  let load!: (preferences: object) => void;
  const preferences = new Promise<object>((resolve) => { load = resolve; });
  answer((url) => url.endsWith('/users/me/preferences') ? preferences : undefined);
  await openPage();
  expect(screen.getAllByText('Forecast')).not.toHaveLength(0);
  expect(screen.queryByText(/°/)).not.toBeInTheDocument();
  await act(async () => { load({ temperature_unit: 'fahrenheit' }); });
  expect(await screen.findAllByText('50 to 64 °F')).toHaveLength(2);
}));
