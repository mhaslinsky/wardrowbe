import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import DashboardLayout from '@/app/dashboard/layout';
import { Providers } from '@/app/providers';
import StudioEditorPage from '@/app/dashboard/outfits/new/page';
import AccountPage from '@/app/dashboard/settings/account/page';
import SuggestionsPage from '@/app/dashboard/settings/suggestions/page';
import WardrobePage from '@/app/dashboard/wardrobe/page';
import { Today } from '@/components/look/today';
import { api, getAccessToken, setAccessToken } from '@/lib/api';
import { applySessionToken } from '@/lib/hooks/use-session-token';

const session = vi.hoisted(() => {
  const listeners = new Set<() => void>();
  let current: unknown;
  return {
    get: () => current,
    set: (next: unknown) => { current = next; listeners.forEach((listener) => listener()); },
    subscribe: (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
  };
});

// A session that every reader hears change, as the real provider's does.
vi.mock('next-auth/react', async () => {
  const { useSyncExternalStore } = await import('react');
  return {
    useSession: () => useSyncExternalStore(session.subscribe, session.get),
    SessionProvider: ({ children }: { children: React.ReactNode }) => children,
    signIn: vi.fn(),
    signOut: vi.fn(),
  };
});
vi.mock('next/image', () => ({ default: ({ fill, priority, unoptimized, ...props }: any) => <img {...props} /> }));

vi.mock('@/components/ui/select', () => ({
  Select: ({ value, onValueChange, children }: { value: string; onValueChange: (value: string) => void; children: React.ReactNode }) => <select value={value} onChange={(event) => onValueChange(event.target.value)}>{children}</select>,
  SelectContent: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  SelectItem: ({ value, children }: { value: string; children: React.ReactNode }) => <option value={value}>{children}</option>,
  SelectTrigger: () => null,
  SelectValue: () => null,
}));

const signedIn = (account: string) => ({
  status: 'authenticated',
  data: { user: { id: account }, accessToken: `token-${account}`, expires: '' },
});
const AWAY = { status: 'unauthenticated', data: null };

const NAMES: Record<string, string> = { one: 'Velvet blazer', two: 'Denim jacket' };
// Matching requests wait here until they are let through.
let held: { matches: (request: Request) => boolean; until: Promise<void> }[] = [];
type Request = { path: string; account: string; method: string; query: string };
let asked: Request[] = [];

function hold(matches: (request: Request) => boolean) {
  let release!: () => void;
  held.push({ matches, until: new Promise<void>((resolve) => { release = resolve; }) });
  return async () => { await act(async () => { release(); }); };
}
const writes = () => asked.filter((request) => request.method !== 'GET').map(({ method, path, account }) => `${method} ${path} as ${account}`);

function answer(path: string, account: string) {
  const name = NAMES[account];
  const piece = {
    id: `${account}-piece`, name, type: 'jacket', status: 'ready', needs_wash: false, is_archived: false,
    colors: [], tags: {}, thumbnail_url: `/${account}.webp`, image_url: `/${account}.webp`,
  };
  const outfit = { id: `${account}-outfit`, name: `${name} look`, occasion: 'casual', items: [piece] };
  if (path === '/items') return { items: [piece], total: 1, page: 1, page_size: 20, has_more: false };
  if (path === `/items/${account}-piece`) return piece;
  if (path === '/suggestions') return [{ id: `${account}-suggestion`, status: 'suggested', origin: 'on_demand', outfit, outfit_rating: null }];
  if (path === '/wears') return { wears: [], has_more: false };
  if (path === '/users/me') return { id: account, timezone: 'UTC', onboarding_completed: true, location_name: `Town ${account}`, locale: 'en' };
  if (path === '/users/me/preferences') return { temperature_unit: 'celsius', default_occasion: 'casual', variety_level: 'moderate', color_season: null, standing_rules: [], preview_preferences: { lines: [], tuck: 'outfit', rev: 'rev' } };
  return undefined;
}

beforeEach(() => {
  held = [];
  asked = [];
  window.localStorage.clear();
  window.sessionStorage.clear();
  setAccessToken(null);
  session.set(signedIn('one'));
  vi.mocked(global.fetch).mockImplementation(async (input, init) => {
    const url = new URL(String(input), 'http://app');
    const path = url.pathname.replace('/api/v1', '');
    const token = (init?.headers as Record<string, string> | undefined)?.Authorization;
    const account = token?.replace('Bearer token-', '') ?? '';
    const request = { path, account, method: init?.method ?? 'GET', query: url.search };
    asked.push(request);
    await Promise.all(held.filter((wait) => wait.matches(request)).map((wait) => wait.until));
    const body = request.method === 'GET' ? answer(path, account) : JSON.parse(String(init?.body));
    return new Response(JSON.stringify(body ?? {}), { status: body === undefined ? 404 : 200 });
  });
});
afterEach(() => { vi.mocked(global.fetch).mockReset(); });

const show = () => render(
  <Providers posthog={{}} replayAllowed={false}>
    <DashboardLayout>
      <section aria-label="closet"><WardrobePage /></section>
      <section aria-label="build"><StudioEditorPage /></section>
      <section aria-label="today"><Today /></section>
    </DashboardLayout>
  </Providers>,
);

// Every text, label and picture address in the document.
const drawn = () => document.body.innerHTML;
const screens = ['closet', 'build', 'today'];
const drawsOnEvery = (account: string) => waitFor(() => {
  for (const name of screens) {
    expect(screen.getByRole('region', { name }).innerHTML, name).toContain(`/${account}.webp`);
  }
});

describe('another account in the same tab', () => {
  it('draws nothing of the first account once the session is the second', async () => {
    show();
    await drawsOnEvery('one');

    const release = hold((request) => request.account === 'two');
    const before = asked.length;
    act(() => session.set(signedIn('two')));
    expect(drawn()).not.toContain(NAMES.one);
    expect(drawn()).not.toContain('/one.webp');

    await release();
    await drawsOnEvery('two');
    expect(new Set(asked.slice(before).map((request) => request.account))).toEqual(new Set(['two']));
    expect(drawn()).not.toContain(NAMES.one);
    expect(drawn()).not.toContain('/one.webp');
  });

  it('drops the first token when the second account has none', async () => {
    const Reader = () => {
      useQuery({ queryKey: ['bare'], queryFn: () => api.get('/bare'), retry: false });
      return null;
    };
    render(<Providers posthog={{}} replayAllowed={false}><Reader /></Providers>);
    await waitFor(() => expect(asked).toContainEqual(expect.objectContaining({ path: '/bare', account: 'one' })));
    const before = asked.length;

    // Its sign-in reached no backend, so it has no token.
    act(() => session.set({ status: 'authenticated', data: { user: { id: 'two' }, expires: '' } }));

    await waitFor(() => expect(asked.slice(before).map((request) => request.path)).toContain('/bare'));
    expect(asked.slice(before).filter((request) => request.path === '/bare').map((request) => request.account)).toEqual(['']);
  });

  it('draws no late answer to the first account', async () => {
    // The profile is let through, because the screens ask for their lists only after it.
    const releaseOne = hold((request) => request.account === 'one' && request.path !== '/users/me');
    show();
    await waitFor(() => expect(asked.map((request) => request.path)).toEqual(expect.arrayContaining(['/items', '/suggestions', '/wears'])));

    act(() => session.set(signedIn('two')));
    await drawsOnEvery('two');
    await releaseOne();

    expect(drawn()).not.toContain(NAMES.one);
    expect(drawn()).not.toContain('/one.webp');
  });

  it('keeps what was read and built when the same session goes and comes back', async () => {
    show();
    await drawsOnEvery('one');
    const board = within(screen.getByRole('region', { name: 'build' }));
    fireEvent.click(board.getAllByRole('button', { name: 'pin' })[0]);
    expect(board.getAllByRole('button', { pressed: true })).toHaveLength(1);
    const reads = asked.length;

    act(() => session.set(AWAY));
    act(() => session.set(signedIn('one')));

    await drawsOnEvery('one');
    expect(board.getAllByRole('button', { pressed: true })).toHaveLength(1);
    // The profile is re-read by its own readers, which unmount with the token; no list is.
    expect(asked.slice(reads).filter((request) => request.path !== '/users/me')).toEqual([]);
  });

  it('asks for no list twice on the first sign-in, /items included', async () => {
    session.set({ status: 'loading', data: null });
    show();
    act(() => session.set(signedIn('one')));
    await drawsOnEvery('one');

    const lists = asked
      .filter((request) => ['/items', '/suggestions', '/wears', '/users/me/preferences'].includes(request.path))
      .map((request) => request.path + request.query);
    expect(lists.length).toBeGreaterThan(4);
    expect(lists).toEqual(Array.from(new Set(lists)));
  });

  it('keeps a screen and its query store through the first sign-in', async () => {
    const clients: QueryClient[] = [];
    const Typed = () => {
      clients.push(useQueryClient());
      const [word, setWord] = useState('');
      return <input aria-label="word" value={word} onChange={(event) => setWord(event.target.value)} />;
    };
    session.set({ status: 'loading', data: null });
    render(<Providers posthog={{}} replayAllowed={false}><Typed /></Providers>);
    fireEvent.change(screen.getByRole('textbox', { name: 'word' }), { target: { value: 'linen' } });

    act(() => session.set(signedIn('one')));

    expect(screen.getByRole('textbox', { name: 'word' })).toHaveValue('linen');
    expect(new Set(clients).size).toBe(1);
  });
});

describe('a save of a screen of the previous account', () => {
  const settings = (open: boolean) => (
    <Providers posthog={{}} replayAllowed={false}>
      <DashboardLayout>{open ? <><AccountPage /><SuggestionsPage /></> : <p>elsewhere</p>}</DashboardLayout>
    </Providers>
  );
  const typeTown = async (town: string) => {
    const field = await screen.findByDisplayValue('Town one');
    fireEvent.change(field, { target: { value: town } });
  };

  it('still goes out when the person only leaves the page', async () => {
    const view = render(settings(true));
    await typeTown('Left unsaved');

    view.rerender(settings(false));

    await waitFor(() => expect(writes()).toEqual(['PATCH /users/me as one']));
  });

  it('is not sent from a field that never lost focus, after a sign-out and another sign-in', async () => {
    render(settings(true));
    await typeTown('Typed by one');
    act(() => session.set(AWAY));

    act(() => session.set(signedIn('two')));
    await screen.findByDisplayValue('Town two');

    expect(writes()).toEqual([]);
    expect(getAccessToken()).toBe('token-two');
  });

  it('is not sent when it was waiting behind another, and the first account can save again later', async () => {
    const release = hold((request) => request.method === 'PATCH');
    render(settings(true));
    await screen.findByDisplayValue('Town one');
    const unit = screen.getByText('temperature.unit').parentElement!.querySelector('select')!;
    fireEvent.change(unit, { target: { value: 'fahrenheit' } });
    fireEvent.change(unit, { target: { value: 'celsius' } });
    await waitFor(() => expect(writes()).toHaveLength(1));

    act(() => session.set(signedIn('two')));
    await release();
    await screen.findByDisplayValue('Town two');
    expect(writes()).toEqual(['PATCH /users/me/preferences as one']);
    expect(getAccessToken()).toBe('token-two');

    act(() => session.set(signedIn('one')));
    fireEvent.change(await screen.findByDisplayValue('Town one'), { target: { value: 'Back again' } });
    fireEvent.blur(screen.getByDisplayValue('Back again'));
    await waitFor(() => expect(writes()).toContain('PATCH /users/me as one'));
  });

  it('never makes its old session the token again', async () => {
    render(settings(false));
    act(() => session.set(signedIn('two')));

    applySessionToken(signedIn('one').data);

    expect(getAccessToken()).toBe('token-two');
  });
});
