import { act, render, waitFor } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { createElement } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { initializePostHog, recordingOptions, type PostHogRuntimeConfig } from '@/lib/posthog';
import { createQueryClient } from '@/lib/query-client';
import { queryKeys } from '@/lib/hooks/query-keys';
import { sessionMock } from './setup';

const posthog = vi.hoisted(() => ({
  identify: vi.fn(),
  init: vi.fn(),
  reset: vi.fn(),
  startSessionRecording: vi.fn(),
  stopSessionRecording: vi.fn(),
}));
vi.mock('@/lib/posthog-client', () => ({ default: posthog }));

const eligibleAccount = { subject: 'eligible-account', id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa' };
const excludedAccount = { subject: 'excluded-account', id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb' };
const otherAccountId = 'cccccccc-cccc-4ccc-8ccc-cccccccccccc';
const fetchProfile = vi.mocked(fetch);

function selectSession(account: typeof eligibleAccount) {
  sessionMock.data = {
    user: { id: account.subject }, expires: '', accessToken: account.subject, backendUserId: account.id,
  };
  sessionMock.status = 'authenticated';
}

function signIn(account: typeof eligibleAccount) {
  selectSession(account);
  fetchProfile.mockResolvedValueOnce(Response.json({ id: account.id }));
}

it('without a key PostHog does not initialize', async () => {
  expect(await initializePostHog({}, 'masked.example')).toBeUndefined();
  expect(posthog.init).not.toHaveBeenCalled();
});

it('unmasked hosts embed photos; other hosts block images and mask measurements', async () => {
  expect(recordingOptions('allowed.example', ' other.example, ALLOWED.example ')).toEqual({ inlineImages: true, dataURLOptions: { type: 'image/webp', quality: 0.6 } });
  for (const hosts of ['', 'allowed.example', 'masked.example.evil']) {
    const options = recordingOptions('masked.example', hosts);
    expect(options).not.toHaveProperty('inlineImages');
    expect(options).not.toHaveProperty('dataURLOptions');
    document.body.innerHTML = '<img><picture></picture><canvas></canvas><video></video><section data-posthog-measurements><span>178 cm</span><input value="178"></section>';
    expect(Array.from(document.querySelectorAll(options.blockSelector!)).map((node) => node.tagName))
      .toEqual(['IMG', 'PICTURE', 'CANVAS', 'VIDEO']);
    expect(document.querySelector('span')!.matches(options.maskTextSelector!)).toBe(true);
    expect(document.querySelector('input')!.matches(options.maskTextSelector!)).toBe(true);
  }
  await initializePostHog({ key: 'test-key' }, 'masked.example');
  expect(posthog.init).toHaveBeenCalledWith('test-key', expect.objectContaining({
    autocapture: false, capture_dead_clicks: false, rageclick: false, capture_heatmaps: false,
    capture_performance: false, capture_pageview: true, capture_exceptions: true,
    disable_session_recording: true,
  }));
});

describe('PostHogProvider replay', () => {
  beforeEach(() => {
    vi.resetModules();
    vi.clearAllMocks();
    fetchProfile.mockReset();
    sessionMock.data = null;
    sessionMock.status = 'unauthenticated';
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  async function renderProvider(noRecordingUserIds?: PostHogRuntimeConfig['noRecordingUserIds']) {
    const { PostHogProvider } = await import('@/components/posthog-provider');
    const config = { key: 'test-key', noRecordingUserIds };
    const client = createQueryClient();
    const provider = () => createElement(QueryClientProvider, { client },
      createElement(PostHogProvider, { config }));
    const view = render(provider(), { reactStrictMode: true });
    return { rerender: () => view.rerender(provider()), client };
  }

  it('stops replay for a listed account', async () => {
    signIn(excludedAccount);
    await renderProvider([otherAccountId, excludedAccount.id]);

    await waitFor(() => expect(posthog.identify).toHaveBeenCalledWith(excludedAccount.id));
    expect(posthog.startSessionRecording).not.toHaveBeenCalled();
  });

  it.each([
    { account: 'an unlisted account', noRecordingUserIds: [excludedAccount.id, otherAccountId] },
    { account: 'an account when the list is empty', noRecordingUserIds: [] },
    { account: 'an account when the list is unset', noRecordingUserIds: undefined },
  ])('starts replay once after identifying $account', async ({ noRecordingUserIds }) => {
    signIn(eligibleAccount);
    await renderProvider(noRecordingUserIds);

    await waitFor(() => expect(posthog.identify).toHaveBeenCalledWith(eligibleAccount.id));
    expect(posthog.startSessionRecording).toHaveBeenCalledOnce();
    expect(posthog.startSessionRecording).toHaveBeenCalledAfter(posthog.identify);
  });

  it('stops replay when the backend account changes under the same sign-in ID', async () => {
    signIn(eligibleAccount);
    const { rerender } = await renderProvider();
    await waitFor(() => expect(posthog.startSessionRecording).toHaveBeenCalledOnce());

    signIn({ ...excludedAccount, subject: eligibleAccount.subject });
    rerender();

    expect(posthog.stopSessionRecording).toHaveBeenCalledOnce();
    await waitFor(() => expect(posthog.identify).toHaveBeenCalledWith(excludedAccount.id));
    expect(posthog.startSessionRecording).toHaveBeenCalledOnce();
  });

  it('keeps replay off after the session becomes unknown', async () => {
    signIn(eligibleAccount);
    const { rerender } = await renderProvider();
    await waitFor(() => expect(posthog.startSessionRecording).toHaveBeenCalledOnce());
    posthog.stopSessionRecording.mockClear();
    posthog.identify.mockClear();

    sessionMock.data = null;
    sessionMock.status = 'loading';
    rerender();

    expect(posthog.stopSessionRecording, 'an unknown session must stop replay').toHaveBeenCalledOnce();
    expect(posthog.startSessionRecording).toHaveBeenCalledOnce();

    const currentProfile = Promise.withResolvers<Response>();
    selectSession(eligibleAccount);
    fetchProfile.mockReturnValueOnce(currentProfile.promise);
    rerender();

    expect(fetchProfile).toHaveBeenCalledTimes(2);
    expect(posthog.startSessionRecording).toHaveBeenCalledOnce();

    await act(async () => currentProfile.resolve(Response.json({ id: eligibleAccount.id })));
    await waitFor(() => expect(posthog.identify).toHaveBeenCalledWith(eligibleAccount.id));
    expect(posthog.startSessionRecording).toHaveBeenCalledOnce();
  });

  it('keeps replay off after the profile becomes unresolved during a refetch', async () => {
    signIn(eligibleAccount);
    const { client } = await renderProvider();
    await waitFor(() => expect(posthog.startSessionRecording).toHaveBeenCalledOnce());

    const response = Promise.withResolvers<Response>();
    fetchProfile.mockReturnValueOnce(response.promise);
    const key = queryKeys.authUserForSession(eligibleAccount.subject, eligibleAccount.id);
    const refetch = client.refetchQueries({ queryKey: key });
    await waitFor(() => expect(posthog.stopSessionRecording).toHaveBeenCalledOnce());

    await act(async () => {
      response.resolve(Response.json({ id: eligibleAccount.id }));
      await refetch;
    });
    await waitFor(() => expect(posthog.identify).toHaveBeenCalledTimes(2));
    expect(posthog.startSessionRecording).toHaveBeenCalledOnce();
  });

  it('disables replay and warns once when the server flags an invalid exclusion list', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    signIn(eligibleAccount);
    const { rerender } = await renderProvider(null);
    await waitFor(() => expect(posthog.identify).toHaveBeenCalledWith(eligibleAccount.id));
    rerender();

    expect(posthog.startSessionRecording).not.toHaveBeenCalled();
    expect(warn).toHaveBeenCalledExactlyOnceWith(
      'Invalid POSTHOG_NO_RECORDING_USER_IDS. Session replay is disabled.',
    );
  });

  it('keeps replay off when an initially signed-out page gains a session', async () => {
    const { rerender } = await renderProvider();
    await waitFor(() => expect(posthog.reset).toHaveBeenCalledOnce());

    signIn(eligibleAccount);
    rerender();
    await waitFor(() => expect(posthog.identify).toHaveBeenCalledWith(eligibleAccount.id));
    expect(posthog.startSessionRecording).not.toHaveBeenCalled();
  });

  it('stops replay before resetting at sign-out', async () => {
    signIn(eligibleAccount);
    const { rerender } = await renderProvider();
    await waitFor(() => expect(posthog.startSessionRecording).toHaveBeenCalledOnce());

    posthog.stopSessionRecording.mockClear();
    posthog.reset.mockClear();
    sessionMock.data = null;
    sessionMock.status = 'unauthenticated';
    rerender();

    expect(posthog.stopSessionRecording).toHaveBeenCalledOnce();
    expect(posthog.stopSessionRecording).toHaveBeenCalledBefore(posthog.reset);
    expect(posthog.startSessionRecording).toHaveBeenCalledOnce();
  });
});
