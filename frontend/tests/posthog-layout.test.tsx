import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import RootLayout from '@/app/layout';

const { readSession, readHeaders } = vi.hoisted(() => ({
  readSession: vi.fn(),
  readHeaders: vi.fn(() => new Headers()),
}));

vi.mock('next/font/google', () => ({ Inter: () => ({ variable: 'font-inter' }) }));
vi.mock('next/headers', () => ({ headers: readHeaders }));
vi.mock('next-auth', () => ({ getServerSession: readSession }));
vi.mock('@/app/providers', () => ({
  Providers: ({ posthog, replayAllowed }: { posthog: object; replayAllowed?: boolean }) => (
    <div data-replay-allowed={replayAllowed} data-props={JSON.stringify(posthog)} />
  ),
}));

const excludedId = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';
const friendId = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb';

beforeEach(() => {
  vi.stubEnv('POSTHOG_KEY', undefined);
  vi.stubEnv('POSTHOG_NO_RECORDING_USER_IDS', excludedId.toUpperCase());
  readSession.mockReset();
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

function signedIn(backendUserId?: string) {
  readSession.mockImplementation(async ({ callbacks }) => callbacks.session({
    token: { sub: 'external-account', backendUserId },
  }));
}

async function renderPage() {
  return renderToStaticMarkup(await RootLayout({ children: null }));
}

it('renders no for a listed Wardrowbe id and omits the exclusion list', async () => {
  signedIn(excludedId);
  const page = await renderPage();
  expect(page).toContain('data-replay-allowed="false"');
  expect(page.toLowerCase()).not.toContain(excludedId);
  expect(readSession).toHaveBeenCalledTimes(1);
});

it('renders yes for a signed-in account outside the list', async () => {
  signedIn(friendId);
  const page = await renderPage();
  expect(page).toContain('data-replay-allowed="true"');
  expect(page).not.toContain(friendId);
  expect(readSession).toHaveBeenCalledTimes(1);
});

it('renders no when signed out', async () => {
  readSession.mockResolvedValue(null);
  expect(await renderPage()).toContain('data-replay-allowed="false"');
});

it('renders no when the Wardrowbe id is unresolved', async () => {
  signedIn();
  expect(await renderPage()).toContain('data-replay-allowed="false"');
});

it('disables replay for everyone with an invalid setting and logs once without the values', async () => {
  const invalidValue = 'invalid-replay-exclusion';
  vi.stubEnv('POSTHOG_NO_RECORDING_USER_IDS', `${excludedId}, ${invalidValue}`);
  const warning = vi.spyOn(console, 'warn').mockImplementation(() => {});
  signedIn(friendId);

  expect(await renderPage()).not.toContain(invalidValue);
  expect(await renderPage()).toContain('data-replay-allowed="false"');
  expect(warning).toHaveBeenCalledExactlyOnceWith(
    'Invalid POSTHOG_NO_RECORDING_USER_IDS. Session replay is disabled.',
  );
});

it.each(['   ', undefined])('renders yes for a signed-in account with a blank or unset list (%s)', async (setting) => {
  vi.stubEnv('POSTHOG_NO_RECORDING_USER_IDS', setting);
  signedIn(friendId);
  expect(await renderPage()).toContain('data-replay-allowed="true"');
});
