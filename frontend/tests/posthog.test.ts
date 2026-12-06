import { act, render, waitFor } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { createElement } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PostHogProvider } from '@/components/posthog-provider';
import { initializePostHog, recordingOptions } from '@/lib/posthog';
import { createQueryClient } from '@/lib/query-client';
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
    vi.clearAllMocks();
    fetchProfile.mockReset();
    sessionMock.data = null;
    sessionMock.status = 'unauthenticated';
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  function renderProvider(noRecordingUserIds?: string) {
    const config = { key: 'test-key', noRecordingUserIds };
    const client = createQueryClient();
    const provider = () => createElement(QueryClientProvider, { client },
      createElement(PostHogProvider, { config }));
    const view = render(provider(), { reactStrictMode: true });
    return () => view.rerender(provider());
  }

  it('stops replay for a listed account', async () => {
    signIn(excludedAccount);
    renderProvider(` ${otherAccountId}, ${excludedAccount.id.toUpperCase()} `);

    await waitFor(() => expect(posthog.identify).toHaveBeenCalledWith(excludedAccount.id));
    expect(posthog.stopSessionRecording).toHaveBeenCalledOnce();
    expect(posthog.startSessionRecording).not.toHaveBeenCalled();
  });

  it.each([
    { account: 'an unlisted account', noRecordingUserIds: `${excludedAccount.id}, ${otherAccountId}` },
    { account: 'an account when the list is empty', noRecordingUserIds: '' },
    { account: 'an account when the list is unset', noRecordingUserIds: undefined },
  ])('starts replay once after identifying $account', async ({ noRecordingUserIds }) => {
    signIn(eligibleAccount);
    renderProvider(noRecordingUserIds);

    await waitFor(() => expect(posthog.identify).toHaveBeenCalledWith(eligibleAccount.id));
    expect(posthog.startSessionRecording).toHaveBeenCalledOnce();
    expect(posthog.startSessionRecording).toHaveBeenCalledAfter(posthog.identify);
  });

  it.each([
    { direction: 'to an excluded account', previous: eligibleAccount, next: excludedAccount, startsBefore: 1 },
    { direction: 'to an eligible account', previous: excludedAccount, next: eligibleAccount, startsBefore: 0 },
    {
      direction: 'to a different backend account with the same sign-in ID',
      previous: eligibleAccount,
      next: { ...excludedAccount, subject: eligibleAccount.subject },
      startsBefore: 1,
    },
  ])('updates replay when switching $direction', async ({
    previous, next, startsBefore,
  }) => {
    signIn(previous);
    const rerender = renderProvider(excludedAccount.id);
    await waitFor(() => expect(posthog.identify).toHaveBeenCalledWith(previous.id));
    expect(posthog.startSessionRecording).toHaveBeenCalledTimes(startsBefore);
    posthog.stopSessionRecording.mockClear();

    const nextProfile = Promise.withResolvers<Response>();
    selectSession(next);
    fetchProfile.mockReturnValueOnce(nextProfile.promise);
    rerender();

    if (startsBefore) {
      expect(posthog.stopSessionRecording, 'replay must stop before the next profile resolves')
        .toHaveBeenCalledOnce();
    }
    expect(fetchProfile, 'the new session must fetch its own profile').toHaveBeenCalledTimes(2);
    expect(posthog.identify).not.toHaveBeenCalledWith(next.id);
    expect(posthog.startSessionRecording).toHaveBeenCalledTimes(startsBefore);

    await act(async () => nextProfile.resolve(Response.json({ id: next.id })));
    await waitFor(() => expect(posthog.identify).toHaveBeenCalledWith(next.id));
    expect(posthog.startSessionRecording).toHaveBeenCalledOnce();
  });

  it('stops replay when the session becomes unknown and waits for a fresh profile on return', async () => {
    signIn(eligibleAccount);
    const rerender = renderProvider();
    await waitFor(() => expect(posthog.startSessionRecording).toHaveBeenCalledOnce());
    posthog.stopSessionRecording.mockClear();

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
    await waitFor(() => expect(posthog.startSessionRecording).toHaveBeenCalledTimes(2));
  });

  it.each([
    { format: 'a JSON array containing the active account', value: JSON.stringify([eligibleAccount.id]) },
    { format: 'a list with an invalid id', value: `${excludedAccount.id}, not-a-user-id` },
    { format: 'a list with an empty entry', value: `${excludedAccount.id}, ` },
  ])('disables replay and warns once for $format', async ({ value }) => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    signIn(eligibleAccount);
    const rerender = renderProvider(value);
    await waitFor(() => expect(posthog.identify).toHaveBeenCalledWith(eligibleAccount.id));
    rerender();

    expect(posthog.startSessionRecording, 'a malformed exclusion list must block replay')
      .not.toHaveBeenCalled();
    expect(warn).toHaveBeenCalledExactlyOnceWith(
      'Invalid POSTHOG_NO_RECORDING_USER_IDS. Session replay is disabled.',
    );
  });

  it('does not start while signed out and stops replay before resetting at sign-out', async () => {
    const rerender = renderProvider();
    await waitFor(() => expect(posthog.reset).toHaveBeenCalledOnce());
    expect(posthog.startSessionRecording).not.toHaveBeenCalled();

    signIn(eligibleAccount);
    rerender();
    await waitFor(() => expect(posthog.identify).toHaveBeenCalledWith(eligibleAccount.id));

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
