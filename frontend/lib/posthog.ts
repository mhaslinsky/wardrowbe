import type { PostHog, PostHogConfig } from 'posthog-js';

export interface PostHogRuntimeConfig {
  key?: string;
  host?: string;
  unmaskedHosts?: string;
}

export const measurementSelector = '[data-posthog-measurements]';
export const imageSelector = 'img, picture, canvas, video';
// Replay blocks tokens, sensitive URLs, notification topics, and family invite codes on every host.
export const secretSelector = '[data-posthog-secret]';

/** `*` unmasks every host; `*.example.com` unmasks its subdomains but not example.com itself. */
export function isUnmaskedHost(hostname: string, unmaskedHosts = '') {
  const host = hostname.toLowerCase();
  return unmaskedHosts.split(',').some((entry) => {
    const pattern = entry.trim().toLowerCase();
    if (pattern === '*') return true;
    if (pattern.startsWith('*.')) {
      return pattern.length > 2 && host.endsWith(pattern.slice(1)) && host.length > pattern.length - 1;
    }
    return pattern !== '' && pattern === host;
  });
}

export function recordingOptions(hostname: string, unmaskedHosts = '') {
  return isUnmaskedHost(hostname, unmaskedHosts) ? {
    maskAllInputs: false,
    blockSelector: secretSelector,
    recordBody: false,
    recordHeaders: false,
    inlineImages: true,
    dataURLOptions: { type: 'image/webp', quality: 0.6 },
  } : {
    maskAllInputs: true,
    blockSelector: `${imageSelector}, ${secretSelector}`,
    recordBody: false,
    recordHeaders: false,
    maskTextSelector: `${measurementSelector}, ${measurementSelector} *`,
  };
}

let client: PostHog | undefined;
let replay: PostHog | null | undefined;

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
      session_recording: recordingOptions(hostname, config.unmaskedHosts),
    };
    posthog.init(config.key, options);
    client = posthog;
  }
  return client;
}

export function startPostHogReplay(posthog: PostHog) {
  if (replay !== undefined) return;
  replay = posthog;
  try {
    posthog.startSessionRecording();
  } catch {
    stopPostHogReplay();
    console.error('PostHog failed to start session replay.');
  }
}

export function stopPostHogReplay() {
  const recording = replay;
  replay = null;
  try {
    recording?.stopSessionRecording();
    if (recording?.sessionRecording) {
      // Drain pending compression so the second stop detaches the session listener before rotation.
      recording.sessionRecording.flushBeforeIdentityReset();
      recording.stopSessionRecording();
    }
  } catch {
    console.error('PostHog failed to stop session replay.');
  }
}

export function resetPostHog() {
  stopPostHogReplay();
  client?.reset();
}
