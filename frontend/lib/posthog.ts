import type { PostHog, PostHogConfig } from 'posthog-js';

export interface PostHogRuntimeConfig {
  key?: string;
  host?: string;
  unmaskedHosts?: string;
  noRecordingUserIds?: readonly string[] | null;
}

export const measurementSelector = '[data-posthog-measurements]';
export const imageSelector = 'img, picture, canvas, video';

export const authTransitionStorageKey = 'wardrowbe.auth-transition';

const userIdPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function isWardrowbeUserId(value: unknown): value is string {
  return typeof value === 'string' && value.length === 36 && userIdPattern.test(value);
}

export function parseNoRecordingUserIds(value?: string): readonly string[] | null {
  const list = value?.trim();
  const ids = list ? list.split(',').map((id) => id.trim().toLowerCase()) : [];
  return ids.every(isWardrowbeUserId) ? Array.from(new Set(ids)) : null;
}

export function recordingOptions(hostname: string, unmaskedHosts = '') {
  const unmasked = unmaskedHosts.split(',').some((host) =>
    host.trim().toLowerCase() === hostname.toLowerCase(),
  );
  return unmasked ? {
    inlineImages: true,
    dataURLOptions: { type: 'image/webp', quality: 0.6 },
  } : {
    blockSelector: imageSelector,
    maskTextSelector: `${measurementSelector}, ${measurementSelector} *`,
  };
}

let client: PostHog | undefined;

interface ReplayAccount {
  subject: string;
  userId: string;
}

type PageReplay =
  | { status: 'waiting' }
  | { status: 'off' }
  | { status: 'eligible' | 'recording'; account: ReplayAccount };

let pageReplay: PageReplay = { status: 'waiting' };

export function observePostHogSession(
  status: 'loading' | 'authenticated' | 'unauthenticated',
  account: ReplayAccount | null,
  excludedUserIds: PostHogRuntimeConfig['noRecordingUserIds'],
) {
  if (pageReplay.status === 'off') return;
  if (excludedUserIds === null) {
    stopPostHogReplay();
    return;
  }
  if (status === 'loading' && pageReplay.status === 'waiting') return;

  if (status !== 'authenticated' || !account ||
      excludedUserIds?.includes(account.userId.toLowerCase())) {
    stopPostHogReplay();
    return;
  }

  if (pageReplay.status === 'waiting') {
    pageReplay = { status: 'eligible', account };
  } else if (pageReplay.account.subject !== account.subject || pageReplay.account.userId !== account.userId) {
    stopPostHogReplay();
  }
}

export function startPostHogReplay(userId: string) {
  if (!client || pageReplay.status !== 'eligible' || pageReplay.account.userId !== userId) return;
  pageReplay = { ...pageReplay, status: 'recording' };
  client.startSessionRecording();
}

export function stopActivePostHogReplay() {
  if (pageReplay.status === 'recording') stopPostHogReplay();
}

export function stopPostHogReplay() {
  const wasRecording = pageReplay.status === 'recording';
  pageReplay = { status: 'off' };
  if (wasRecording) client?.stopSessionRecording();
}

export async function initializePostHog(config: PostHogRuntimeConfig, hostname: string) {
  if (!config.key) return;
  const { default: posthog } = await import('./posthog-client');
  if (!client) {
    const options: Partial<PostHogConfig> = {
      api_host: config.host || 'https://us.i.posthog.com',
      autocapture: false,
      capture_dead_clicks: false,
      rageclick: false,
      capture_heatmaps: false,
      capture_performance: false,
      capture_pageview: true,
      capture_exceptions: true,
      disable_surveys: true,
      disable_product_tours: true,
      disable_conversations: true,
      disable_session_recording: true,
      session_recording: {
        maskAllInputs: true,
        ...recordingOptions(hostname, config.unmaskedHosts),
      },
    };
    posthog.init(config.key, options);
    client = posthog;
  }
  return client;
}

export function stopReplayForAuthTransition() {
  stopPostHogReplay();
  // Proxy logout must stop replay in other tabs without triggering a session fetch.
  try {
    window.localStorage.setItem(authTransitionStorageKey, String(Math.random()));
  } catch {
    console.warn('Could not notify other tabs about the auth change.');
  }
}

export function resetPostHog() {
  stopReplayForAuthTransition();
  client?.reset();
}
