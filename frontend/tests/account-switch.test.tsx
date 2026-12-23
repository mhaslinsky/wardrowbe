import { useQuery } from '@tanstack/react-query';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import DashboardLayout from '@/app/dashboard/layout';
import { Providers } from '@/app/providers';
import StudioEditorPage from '@/app/dashboard/outfits/new/page';
import WardrobePage from '@/app/dashboard/wardrobe/page';
import { Today } from '@/components/look/today';
import { api, setAccessToken } from '@/lib/api';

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

const signedIn = (account: string) => ({
  status: 'authenticated',
  data: { user: { id: account }, accessToken: `token-${account}`, expires: '' },
});
const AWAY = { status: 'unauthenticated', data: null };

const NAMES: Record<string, string> = { one: 'Velvet blazer', two: 'Denim jacket' };
// Requests of an account wait here until it is let through.
let held: Record<string, Promise<void> | undefined> = {};
let asked: { path: string; account: string }[] = [];

function hold(account: string) {
  let release!: () => void;
  held[account] = new Promise<void>((resolve) => { release = resolve; });
  return async () => { await act(async () => { release(); }); };
}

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
  if (path === '/users/me') return { id: account, timezone: 'UTC', onboarding_completed: true };
  if (path === '/users/me/preferences') return { temperature_unit: 'celsius', default_occasion: 'casual' };
  return undefined;
}

beforeEach(() => {
  held = {};
  asked = [];
  window.localStorage.clear();
  window.sessionStorage.clear();
  setAccessToken(null);
  session.set(signedIn('one'));
  vi.mocked(global.fetch).mockImplementation(async (input, init) => {
    const path = new URL(String(input), 'http://app').pathname.replace('/api/v1', '');
    const token = (init?.headers as Record<string, string> | undefined)?.Authorization;
    const account = token?.replace('Bearer token-', '') ?? '';
    asked.push({ path, account });
    await held[account];
    const body = answer(path, account);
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

    const release = hold('two');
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
    await waitFor(() => expect(asked).toContainEqual({ path: '/bare', account: 'one' }));
    const before = asked.length;

    // Its sign-in reached no backend, so it has no token.
    act(() => session.set({ status: 'authenticated', data: { user: { id: 'two' }, expires: '' } }));

    await waitFor(() => expect(asked.slice(before).map((request) => request.path)).toContain('/bare'));
    expect(asked.slice(before).filter((request) => request.path === '/bare')).toEqual([{ path: '/bare', account: '' }]);
  });

  it('draws no late answer to the first account', async () => {
    const releaseOne = hold('one');
    show();
    await waitFor(() => expect(asked.map((request) => request.path)).toContain('/users/me'));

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

  it('reads each list once on the first sign-in', async () => {
    session.set({ status: 'loading', data: null });
    show();
    act(() => session.set(signedIn('one')));
    await drawsOnEvery('one');

    for (const list of ['/suggestions', '/wears', '/users/me/preferences']) {
      expect(asked.filter((request) => request.path === list), list).toHaveLength(1);
    }
  });
});
