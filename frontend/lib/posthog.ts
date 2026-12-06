import type { PostHog, PostHogConfig } from 'posthog-js';

export interface PostHogRuntimeConfig {
  key?: string;
  host?: string;
  unmaskedHosts?: string;
  noRecordingUserIds?: string;
}

export const measurementSelector = '[data-posthog-measurements]';
export const imageSelector = 'img, picture, canvas, video';

const userIdPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function isWardrowbeUserId(value: unknown): value is string {
  return typeof value === 'string' && userIdPattern.test(value);
}

export function parseNoRecordingUserIds(value?: string): ReadonlySet<string> | null {
  const list = value?.trim();
  const ids = list ? list.split(',').map((id) => id.trim().toLowerCase()) : [];
  return ids.every(isWardrowbeUserId) ? new Set(ids) : null;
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

export function resetPostHog() {
  client?.stopSessionRecording();
  client?.reset();
}
