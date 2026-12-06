import { expect, it, vi } from 'vitest';

it.each([
  { scenario: 'with no compression pending', compressEvents: false },
  { scenario: 'with compression pending', compressEvents: true },
])('replay stays off after logout $scenario', async ({ compressEvents }) => {
  vi.resetModules();
  vi.doMock('posthog-js', async (importOriginal) => {
    const { PostHog } = await importOriginal<typeof import('posthog-js')>();
    return { default: new PostHog() };
  });
  const project = crypto.randomUUID();
  vi.stubGlobal('_POSTHOG_REMOTE_CONFIG', {
    [project]: { config: { sessionRecording: { sampleRate: 1 }, hasFeatureFlags: false } },
  });
  vi.mocked(fetch).mockImplementation(async () => Response.json({}));
  const compressionReads = vi.spyOn(CompressionStream.prototype, 'readable', 'get');
  const { initializePostHog, startPostHogReplay, stopPostHogReplay, resetPostHog } = await import('@/lib/posthog');
  const client = await initializePostHog({ key: project, host: 'https://analytics.invalid' }, location.hostname);
  if (!client) throw new Error('PostHog did not initialize');

  try {
    client.set_config({
      session_recording: { ...client.config.session_recording, compress_events: compressEvents },
    });
    const sessionBeforeLogout = client.get_session_id();
    const captured: string[] = [];
    const unsubscribe = client.on('eventCaptured', ({ event }) => captured.push(event));

    startPostHogReplay(client);
    expect(client.sessionRecordingStarted(), 'before logout').toBe(true);
    expect(compressionReads.mock.calls.length > 0, 'snapshot started async compression').toBe(compressEvents);

    resetPostHog();
    expect.soft(client.sessionRecordingStarted(), 'after logout reset').toBe(false);
    window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true }));
    expect.soft(client.sessionRecordingStarted(), 'after pagehide').toBe(false);
    window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }));
    expect.soft(client.sessionRecordingStarted(), 'after pageshow').toBe(false);
    stopPostHogReplay();
    expect.soft(client.sessionRecordingStarted(), 'after a second stop').toBe(false);

    expect(client.get_session_id()).not.toBe(sessionBeforeLogout);
    expect.soft(client.sessionRecordingStarted(), 'after reading the new session ID').toBe(false);
    client.capture('$pageview');
    expect(client.config.capture_pageview).toBe(true);
    expect(client.config.capture_exceptions).toBe(true);
    client.captureException(new Error('Test error'));
    expect(captured).toEqual(expect.arrayContaining(['$pageview', '$exception']));
    expect.soft(client.sessionRecordingStarted(), 'after capturing analytics').toBe(false);
    unsubscribe();
  } finally {
    await client.shutdown();
    vi.doUnmock('posthog-js');
    compressionReads.mockRestore();
    vi.unstubAllGlobals();
  }
});
