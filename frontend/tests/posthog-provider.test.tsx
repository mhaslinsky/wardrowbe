import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { SessionProvider, signIn, signOut, useSession } from 'next-auth/react';
import type { Session } from 'next-auth';
import ts from 'typescript';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

vi.unmock('next-auth/react');
const { client, initialize } = vi.hoisted(() => {
  const client = {
    identify: vi.fn(),
    reset: vi.fn(),
    startSessionRecording: vi.fn(),
    stopSessionRecording: vi.fn(),
  };
  return { client, initialize: vi.fn() };
});

const firstAccount: Session = { user: { id: 'first-account' }, expires: '', accessToken: crypto.randomUUID() };
const secondAccount: Session = { user: { id: 'second-account' }, expires: '', accessToken: crypto.randomUUID() };

let nextSession: Promise<Session | null>;
let replyToAuth: Promise<Response>;
let sessionRequests: number;
let fetchMock: ReturnType<typeof vi.fn>;
let updateSession: ReturnType<typeof useSession>['update'];

function SessionStatus() {
  const { data, status, update } = useSession();
  updateSession = update;
  return <output>{status}:{data?.user.id}</output>;
}

function deferSession() {
  const response = Promise.withResolvers<Session>();
  nextSession = response.promise;
  return response;
}

async function renderPage(replayAllowed: boolean) {
  vi.spyOn(await import('@/lib/posthog'), 'initializePostHog').mockImplementation(initialize);
  const { PostHogProvider } = await import('@/components/posthog-provider');
  const queryClient = new QueryClient();
  function Page({ showProvider = true }: { showProvider?: boolean }) {
    return (
      <SessionProvider>
        <QueryClientProvider client={queryClient}>
          {showProvider && <PostHogProvider config={{}} replayAllowed={replayAllowed} />}
          <SessionStatus />
        </QueryClientProvider>
      </SessionProvider>
    );
  }

  return { ...render(<Page />), Page };
}

function notifyOtherTab() {
  window.dispatchEvent(new StorageEvent('storage', {
    key: 'nextauth.message',
    newValue: JSON.stringify({ event: 'session', data: { trigger: 'signout' } }),
  }));
}

beforeEach(() => {
  vi.resetModules();
  vi.clearAllMocks();
  initialize.mockResolvedValue(client);
  nextSession = Promise.resolve(firstAccount);
  replyToAuth = Promise.resolve(Response.json({ url: window.location.origin }));
  sessionRequests = 0;
  fetchMock = vi.fn(async (input: string) => {
    if (input === '/api/v1/users/me') return Response.json({ id: firstAccount.user.id });
    if (input === '/api/auth/providers') return Response.json({ 'dev-credentials': { type: 'credentials' } });
    if (input === '/api/auth/callback/dev-credentials' || input === '/api/auth/signout') return replyToAuth;
    if (input === '/api/auth/csrf') return Response.json({});
    if (input !== '/api/auth/session') throw new Error('Unexpected session request');
    sessionRequests++;
    return Response.json((await nextSession) ?? {});
  });
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it('starts replay once on a page that says yes, even across provider renders', async () => {
  const { Page, rerender } = await renderPage(true);
  await screen.findByText('authenticated:first-account');
  expect(client.startSessionRecording).toHaveBeenCalledTimes(1);
  rerender(<Page />);
  rerender(<Page showProvider={false} />);
  rerender(<Page />);
  await act(async () => {});
  expect(client.startSessionRecording).toHaveBeenCalledTimes(1);
});

it('never starts replay on a page that says no', async () => {
  await renderPage(false);
  await screen.findByText('authenticated:first-account');
  expect(client.startSessionRecording).not.toHaveBeenCalled();
});

it('stops replay during a same-tab account update and never restarts', async () => {
  await renderPage(true);
  await screen.findByText('authenticated:first-account');
  const pending = deferSession();
  let update: Promise<Session | null>;
  await act(async () => { update = updateSession({}); });
  expect(screen.getByText('loading:first-account')).toBeInTheDocument();
  expect(client.stopSessionRecording).toHaveBeenCalledTimes(1);

  await act(async () => {
    pending.resolve(secondAccount);
    await update;
  });
  expect(screen.getByText('authenticated:second-account')).toBeInTheDocument();
  expect(client.startSessionRecording).toHaveBeenCalledTimes(1);
});

it('stops replay as soon as a second tab posts a session event', async () => {
  await renderPage(true);
  await screen.findByText('authenticated:first-account');
  const pending = deferSession();
  notifyOtherTab();
  expect(sessionRequests).toBe(2);
  expect(screen.getByText('authenticated:first-account')).toBeInTheDocument();
  expect(client.stopSessionRecording).toHaveBeenCalledTimes(1);
  await act(async () => { pending.resolve(secondAccount); });
  expect(screen.getByText('authenticated:second-account')).toBeInTheDocument();
});

it('stops replay during a focus refresh while the session response is pending', async () => {
  await renderPage(true);
  await screen.findByText('authenticated:first-account');
  const pending = deferSession();
  document.dispatchEvent(new Event('visibilitychange'));
  expect(sessionRequests).toBe(2);
  expect(screen.getByText('authenticated:first-account')).toBeInTheDocument();
  expect(client.stopSessionRecording).toHaveBeenCalledTimes(1);
  await act(async () => { pending.resolve(secondAccount); });
  expect(screen.getByText('authenticated:second-account')).toBeInTheDocument();
});

it('does not start replay when initial session responses arrive after a stop', async () => {
  const pending = deferSession();
  await renderPage(true);
  expect(screen.getByText('loading:')).toBeInTheDocument();
  notifyOtherTab();
  expect(sessionRequests).toBe(2);
  await act(async () => { pending.resolve(firstAccount); });
  expect(screen.getByText('authenticated:first-account')).toBeInTheDocument();
  expect(client.startSessionRecording).not.toHaveBeenCalled();
});

it.each([
  ['sign-in', '/api/auth/callback/dev-credentials', () => signIn('dev-credentials', { redirect: false })],
  ['sign-out', '/api/auth/signout', () => signOut({ redirect: false })],
] as const)('stops replay while a same-tab %s request is in flight', async (action, path, changeAccount) => {
  await renderPage(true);
  await screen.findByText('authenticated:first-account');
  const pending = Promise.withResolvers<Response>();
  replyToAuth = pending.promise;
  const sessionChange = changeAccount();
  await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(path, expect.objectContaining({ method: 'post' })));
  expect(client.stopSessionRecording).toHaveBeenCalledTimes(1);
  expect(screen.getByText('authenticated:first-account')).toBeInTheDocument();
  nextSession = Promise.resolve(action === 'sign-out' ? null : secondAccount);
  await act(async () => {
    pending.resolve(Response.json({ url: window.location.origin }));
    await sessionChange;
  });
  expect(client.startSessionRecording).toHaveBeenCalledTimes(1);
});

it('forwards the NextAuth request if the replay SDK throws while stopping', async () => {
  await renderPage(true);
  await screen.findByText('authenticated:first-account');
  const error = vi.spyOn(console, 'error').mockImplementation(() => {});
  client.stopSessionRecording.mockImplementationOnce(() => { throw new Error('Replay stop failed'); });
  nextSession = Promise.resolve(null);
  await act(async () => { await signOut({ redirect: false }); });
  expect(fetchMock).toHaveBeenCalledWith('/api/auth/csrf', expect.anything());
  expect(screen.getByText('unauthenticated:')).toBeInTheDocument();
  expect(error).toHaveBeenCalledWith('PostHog failed to stop session replay.');
});

it('keeps sign-in, sign-out and router APIs out of the replay provider', () => {
  const path = resolve(import.meta.dirname, '../components/posthog-provider.tsx');
  const source = ts.createSourceFile(path, readFileSync(path, 'utf8'), ts.ScriptTarget.Latest, true);
  const forbidden = new Set(['signIn', 'signOut', 'useRouter', 'router', 'redirect']);
  const uses: string[] = [];
  function visit(node: ts.Node) {
    if (ts.isImportDeclaration(node) && ts.isStringLiteral(node.moduleSpecifier)
      && ['next/navigation', 'next/router'].includes(node.moduleSpecifier.text)) {
      uses.push(node.moduleSpecifier.text);
    }
    if (ts.isIdentifier(node) && forbidden.has(node.text)) uses.push(node.text);
    ts.forEachChild(node, visit);
  }
  visit(source);
  expect(uses).toEqual([]);
});
