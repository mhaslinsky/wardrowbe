import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { SessionProvider } from 'next-auth/react';
import { useLayoutEffect } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useAuth } from '@/lib/hooks/use-auth';
import { queryKeys } from '@/lib/hooks/query-keys';
import { useUserProfile } from '@/lib/hooks/use-user';
import { createQueryClient } from '@/lib/query-client';
import type { PostHogRuntimeConfig } from '@/lib/posthog';

vi.unmock('next-auth/react');

const posthog = vi.hoisted(() => ({
  identify: vi.fn(),
  init: vi.fn(),
  reset: vi.fn(),
  startSessionRecording: vi.fn(),
  stopSessionRecording: vi.fn(),
}));
vi.mock('@/lib/posthog-client', () => ({ default: posthog }));

const eligible = { subject: 'eligible', id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa' };
const excluded = { subject: 'excluded', id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb' };
const anotherEligible = { subject: 'another', id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc' };
type Account = typeof eligible;

let account: Account | null;
let recording: boolean;
let pendingSession: Promise<Response> | undefined;
let rejectProfile: boolean;

function sessionResponse(current: Account | null) {
  return Response.json(current ? {
    user: { id: current.subject },
    backendUserId: current.id,
    accessToken: current.subject,
    expires: '2099-01-01',
  } : {});
}

beforeEach(() => {
  vi.resetModules();
  vi.clearAllMocks();
  account = eligible;
  recording = false;
  pendingSession = undefined;
  rejectProfile = false;
  posthog.startSessionRecording.mockImplementation(() => { recording = true; });
  posthog.stopSessionRecording.mockImplementation(() => { recording = false; });
  vi.mocked(fetch).mockImplementation(async (input, options) => {
    const path = new URL(String(input), 'http://localhost').pathname;
    if (path.endsWith('/auth/session')) return pendingSession ?? sessionResponse(account);
    if (path.endsWith('/auth/csrf')) return Response.json({ csrfToken: 'fixture' });
    if (path.endsWith('/auth/signout')) {
      account = null;
      return Response.json({ url: '/login' });
    }
    if (path.endsWith('/users/me')) {
      if (rejectProfile) return Response.json({}, { status: 401 });
      const subject = new Headers(options?.headers).get('authorization')?.slice('Bearer '.length);
      const owner = [eligible, excluded, anotherEligible].find((candidate) => candidate.subject === subject);
      if (!owner) throw new Error('Unexpected profile request');
      return Response.json({ id: owner.id });
    }
    throw new Error(`Unexpected request to ${path}`);
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function publishSessionUpdate() {
  window.dispatchEvent(new StorageEvent('storage', {
    key: 'nextauth.message',
    newValue: JSON.stringify({ event: 'session', data: { trigger: 'getSession' } }),
  }));
}

async function renderPage(config: PostHogRuntimeConfig, previousProfile?: Account) {
  const { PostHogProvider } = await import('@/components/posthog-provider');
  const client = createQueryClient();
  if (previousProfile) client.setQueryData(queryKeys.userProfile, { id: previousProfile.id });
  const recordedWhenProfileRendered = vi.fn();
  function Dashboard() {
    const { user } = useAuth();
    const { data: cachedProfile } = useUserProfile();
    const cachedId = cachedProfile?.id;
    useLayoutEffect(() => {
      if (user) recordedWhenProfileRendered(user.id, recording);
    }, [user]);
    return (
      <>
        <output data-testid="profile">{user?.id}</output>
        <output data-testid="cached-profile">{cachedId}</output>
      </>
    );
  }
  const view = render(
    <SessionProvider>
      <QueryClientProvider client={client}>
        <PostHogProvider config={config} />
        <Dashboard />
      </QueryClientProvider>
    </SessionProvider>,
  );
  return { ...view, recordedWhenProfileRendered };
}

async function showProfile(current: Account) {
  await waitFor(() => expect(screen.getByTestId('profile')).toHaveTextContent(current.id));
  await waitFor(() => expect(posthog.identify).toHaveBeenCalledWith(current.id));
}

const config = { key: 'fixture', noRecordingUserIds: [excluded.id] };

it('stops before the excluded profile renders and never restarts on return', async () => {
  const { recordedWhenProfileRendered } = await renderPage(config);
  await showProfile(eligible);
  expect(recording).toBe(true);

  account = excluded;
  await act(async () => publishSessionUpdate());
  await showProfile(excluded);
  expect(recordedWhenProfileRendered).toHaveBeenCalledWith(excluded.id, false);

  account = eligible;
  await act(async () => publishSessionUpdate());
  await showProfile(eligible);
  expect(recording, 'replay restarted after returning to the original account').toBe(false);
});

it('keeps replay off for the incoming eligible account while old dashboard data is rendered', async () => {
  account = excluded;
  await renderPage(config, excluded);
  await showProfile(excluded);

  account = anotherEligible;
  await act(async () => publishSessionUpdate());
  await showProfile(anotherEligible);
  expect(screen.getByTestId('cached-profile')).toHaveTextContent(excluded.id);
  expect(recording, 'incoming account recorded with the old dashboard cache on screen').toBe(false);
});

it('stops replay synchronously when a second-tab update is pending', async () => {
  await renderPage(config);
  await showProfile(eligible);
  expect(recording).toBe(true);

  const response = Promise.withResolvers<Response>();
  const requestCount = vi.mocked(fetch).mock.calls.length;
  pendingSession = response.promise;
  await act(async () => publishSessionUpdate());
  expect(vi.mocked(fetch).mock.calls.slice(requestCount)).toEqual([
    ['/api/auth/session', expect.anything()],
  ]);
  expect(screen.getByTestId('profile')).toHaveTextContent(eligible.id);
  expect(recording, 'replay was active during the second-tab session request').toBe(false);

  account = anotherEligible;
  response.resolve(sessionResponse(account));
  await showProfile(anotherEligible);
  expect(recording).toBe(false);
});

it('stops replay for a proxy sign-out in another tab before requesting a new session', async () => {
  await renderPage(config);
  await showProfile(eligible);
  expect(recording).toBe(true);

  const requestCount = vi.mocked(fetch).mock.calls.length;
  await act(async () => window.dispatchEvent(new StorageEvent('storage', {
    key: 'wardrowbe.auth-transition',
    newValue: 'pending',
  })));

  expect(recording).toBe(false);
  expect(fetch).toHaveBeenCalledTimes(requestCount);
  expect(screen.getByTestId('profile')).toHaveTextContent(eligible.id);
});

it('starts only after resolving an eligible session on a fresh page', async () => {
  const response = Promise.withResolvers<Response>();
  pendingSession = response.promise;
  await renderPage(config);
  expect(posthog.startSessionRecording).not.toHaveBeenCalled();

  response.resolve(sessionResponse(eligible));
  await showProfile(eligible);
  expect(posthog.startSessionRecording).toHaveBeenCalledOnce();
});

it('loads the login page after a profile 401 signs the session out', async () => {
  const location = { ...window.location, href: 'http://localhost/dashboard' };
  vi.stubGlobal('location', location);
  rejectProfile = true;
  await renderPage(config);

  await waitFor(() => expect(account).toBeNull());
  expect(location.href, 'forced sign-out stayed in the current document').toBe('/login');
});
