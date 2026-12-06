import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, expect, it, vi } from 'vitest';
import RootLayout from '@/app/layout';
import type { PostHogRuntimeConfig } from '@/lib/posthog';

vi.mock('next/font/google', () => ({ Inter: () => ({ variable: 'inter' }) }));
vi.mock('@/app/providers', () => ({
  Providers: ({ posthog }: { posthog: PostHogRuntimeConfig }) => (
    <output>{JSON.stringify(posthog.noRecordingUserIds)}</output>
  ),
}));

afterEach(() => vi.unstubAllEnvs());

it('sends only the invalid flag for a malformed replay setting', async () => {
  vi.stubEnv('POSTHOG_NO_RECORDING_USER_IDS', 'invalid-exclusion-value');
  const html = renderToStaticMarkup(await RootLayout({ children: null }));
  expect(html.includes('invalid-exclusion-value'), 'layout serialized the raw exclusion setting').toBe(false);
  expect(html).toContain('<output>null</output>');
});

it('sends an empty list for a blank setting', async () => {
  vi.stubEnv('POSTHOG_NO_RECORDING_USER_IDS', '   ');
  const html = renderToStaticMarkup(await RootLayout({ children: null }));
  expect(html.includes('<output>[]</output>'), 'blank exclusion setting was not serialized as an empty list').toBe(true);
});

it('serializes normalized account IDs from a valid exclusion setting', async () => {
  const firstId = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';
  const secondId = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb';
  vi.stubEnv('POSTHOG_NO_RECORDING_USER_IDS', ` ${firstId.toUpperCase()}, ${secondId} `);
  const html = renderToStaticMarkup(await RootLayout({ children: null }));
  expect(html).toContain(`<output>${JSON.stringify([firstId, secondId]).replaceAll('"', '&quot;')}</output>`);
});
