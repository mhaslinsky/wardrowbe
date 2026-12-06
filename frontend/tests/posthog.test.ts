import { render, waitFor } from '@testing-library/react';
import { createElement } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { PostHogProvider } from '@/components/posthog-provider';
import { initializePostHog, recordingOptions } from '@/lib/posthog';

const posthog = vi.hoisted(() => ({
  identify: vi.fn(),
  init: vi.fn(),
  reset: vi.fn(),
  startSessionRecording: vi.fn(),
  stopSessionRecording: vi.fn(),
}));
vi.mock('@/lib/posthog-client', () => ({ default: posthog }));

const signedIn = { sessionStatus: 'authenticated' as const, user: { id: 'wardrowbe-account' } };
let auth: typeof signedIn | { sessionStatus: 'unauthenticated' };
vi.mock('@/lib/hooks/use-auth', () => ({ useAuth: () => auth }));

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
    auth = signedIn;
  });

  function renderProvider(noRecordingUserIds?: string) {
    const config = { key: 'test-key', noRecordingUserIds };
    const provider = () => createElement(PostHogProvider, { config });
    const view = render(provider());
    return () => view.rerender(provider());
  }

  it('stops replay for a listed account', async () => {
    renderProvider(`other-account, , ${signedIn.user.id} `);

    await waitFor(() => expect(posthog.identify).toHaveBeenCalledWith(signedIn.user.id));
    expect(posthog.stopSessionRecording).toHaveBeenCalledOnce();
    expect(posthog.startSessionRecording).not.toHaveBeenCalled();
  });

  it.each([
    { account: 'an unlisted account', noRecordingUserIds: `${signedIn.user.id}-other, other-account` },
    { account: 'an account when the list is empty', noRecordingUserIds: '' },
  ])('starts replay once after identifying $account', async ({ noRecordingUserIds }) => {
    renderProvider(noRecordingUserIds);

    await waitFor(() => expect(posthog.identify).toHaveBeenCalledWith(signedIn.user.id));
    expect(posthog.startSessionRecording).toHaveBeenCalledOnce();
    expect(posthog.startSessionRecording).toHaveBeenCalledAfter(posthog.identify);
  });

  it('does not start while signed out and stops replay before resetting at sign-out', async () => {
    auth = { sessionStatus: 'unauthenticated' };
    const rerender = renderProvider();
    await waitFor(() => expect(posthog.reset).toHaveBeenCalledOnce());
    expect(posthog.startSessionRecording).not.toHaveBeenCalled();

    auth = signedIn;
    rerender();
    expect(posthog.identify).toHaveBeenCalledWith(signedIn.user.id);

    posthog.stopSessionRecording.mockClear();
    posthog.reset.mockClear();
    auth = { sessionStatus: 'unauthenticated' };
    rerender();

    expect(posthog.stopSessionRecording).toHaveBeenCalledOnce();
    expect(posthog.stopSessionRecording).toHaveBeenCalledBefore(posthog.reset);
    expect(posthog.startSessionRecording).toHaveBeenCalledOnce();
  });
});
