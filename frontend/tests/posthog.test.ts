import { expect, it, vi } from 'vitest';
import { initializePostHog, isUnmaskedHost, recordingOptions } from '@/lib/posthog';

const { init } = vi.hoisted(() => ({ init: vi.fn() }));
vi.mock('posthog-js', () => ({ default: { init } }));

it('ignores a bare wildcard suffix even on a hostname with a trailing dot', () => {
  for (const host of ['example.com.', 'example.com', '*.', '.', '']) {
    expect(isUnmaskedHost(host, ' *. ')).toBe(false);
  }
});

it('without a key PostHog does not initialize', async () => {
  expect(await initializePostHog({}, 'masked.example')).toBeUndefined();
  expect(init).not.toHaveBeenCalled();
});

it('unmasked hosts embed photos and record typed text; other hosts block images and mask measurements and inputs', async () => {
  const unmasked = { maskAllInputs: false, blockSelector: '[data-posthog-secret]', recordBody: false, recordHeaders: false, inlineImages: true, dataURLOptions: { type: 'image/webp', quality: 0.6 } };
  document.body.innerHTML = '<img><input data-posthog-secret value="wbt_secret"><input value="Mike">';
  const unmaskedBlocked = Array.from(document.querySelectorAll(recordingOptions('any.example', '*').blockSelector!));
  expect(unmaskedBlocked.map((node) => node.getAttribute('value'))).toEqual(['wbt_secret']);
  expect(recordingOptions('allowed.example', ' other.example, ALLOWED.example ')).toEqual(unmasked);
  expect(recordingOptions('anything.example', '*')).toEqual(unmasked);
  expect(recordingOptions('loreen.haslinsky.net', 'other.example, *.haslinsky.net')).toEqual(unmasked);
  for (const [host, hosts] of [
    ['masked.example', ''], ['masked.example', 'allowed.example'], ['masked.example', 'masked.example.evil'],
    ['masked.example', ' , '], ['haslinsky.net', '*.haslinsky.net'], ['evilhaslinsky.net', '*.haslinsky.net'],
    ['haslinsky.net.evil', '*.haslinsky.net'],
  ]) {
    const options = recordingOptions(host, hosts);
    expect(options.maskAllInputs).toBe(true);
    expect(options.recordBody).toBe(false);
    expect(options.recordHeaders).toBe(false);
    expect(options).not.toHaveProperty('inlineImages');
    expect(options).not.toHaveProperty('dataURLOptions');
    document.body.innerHTML = '<img><picture></picture><canvas></canvas><video></video><input data-posthog-secret><section data-posthog-measurements><span>178 cm</span><input value="178"></section>';
    expect(Array.from(document.querySelectorAll(options.blockSelector!)).map((node) => node.tagName))
      .toEqual(['IMG', 'PICTURE', 'CANVAS', 'VIDEO', 'INPUT']);
    expect(document.querySelector('span')!.matches(options.maskTextSelector!)).toBe(true);
    expect(document.querySelector('section input')!.matches(options.maskTextSelector!)).toBe(true);
  }
  await initializePostHog({ key: 'test-key' }, 'masked.example');
  expect(init).toHaveBeenCalledWith('test-key', expect.objectContaining({
    autocapture: false, capture_dead_clicks: false, rageclick: false, capture_heatmaps: false,
    capture_performance: false, capture_pageview: true, capture_exceptions: true,
    disable_session_recording: true,
    session_recording: expect.objectContaining({ maskAllInputs: true, blockSelector: expect.any(String), recordBody: false }),
  }));
});
