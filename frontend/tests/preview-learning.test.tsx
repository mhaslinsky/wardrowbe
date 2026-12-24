import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { AbstractIntlMessages } from 'next-intl';
import { PreviewPhotoSettings } from '@/components/preview-photo-settings';
import { useOutfitPreview } from '@/lib/hooks/use-outfit-preview';
import settings from '@/messages/en/settings.json';
import common from '@/messages/en/common.json';

vi.mock('sonner', () => ({ toast: { error: vi.fn() } }));
vi.mock('next-intl', async (original) => {
  const actual = await original<typeof import('next-intl')>();
  return { ...actual, useTranslations: (namespace?: string) =>
    actual.createTranslator<AbstractIntlMessages, string>({ locale: 'en', namespace, messages: { settings, common } }) };
});

type Learning = { added: number | null; failed: boolean; waiting: boolean };
const quiet: Learning = { added: null, failed: false, waiting: false };
let client: QueryClient;
let stored: { lines: string[]; tuck: string; rev: string; learning: Learning };
let patches: { lines: string[]; tuck: string; rev: string }[];
const reply = (data: unknown, status = 200) => ({ ok: status < 400, status, json: async () => data }) as Response;
const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;

beforeEach(() => {
  client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  stored = { lines: ['Stand tall', 'Look away'], tuck: 'outfit', rev: 'one', learning: quiet };
  patches = [];
  vi.mocked(fetch).mockReset().mockImplementation(async (url, options) => {
    if (options?.method === 'PATCH') {
      const sent = JSON.parse(String(options.body)).preview_preferences;
      patches.push(sent);
      if (sent.rev !== stored.rev) return reply({ detail: 'Preferences changed' }, 409);
      stored = { ...sent, rev: `${stored.rev}+`, learning: quiet };
    }
    if (String(url).endsWith('/preferences')) return reply({ preview_preferences: stored });
    if (String(url).includes('/outfits/')) return reply({ image_url: '/full.jpg', medium_url: '/m.jpg', stale: false, created_at: 'now', comment: '' });
    return reply({ detail: 'NO_PREVIEW_PHOTO' }, 404);
  });
});
afterEach(() => { client.clear(); vi.useRealTimers(); });

const editor = () => screen.findByLabelText('Preview preferences');

it('shows the new list and where it came from once a waiting note is merged', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'], shouldAdvanceTime: true });
  stored.learning = { ...quiet, waiting: true };
  render(<PreviewPhotoSettings />, { wrapper });
  expect(await editor()).toHaveValue('Stand tall\nLook away');
  stored = { ...stored, lines: [...stored.lines, 'Relax the hands'], rev: 'two', learning: { ...quiet, added: 1 } };
  await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
  expect(await editor()).toHaveValue('Stand tall\nLook away\nRelax the hands');
  expect(screen.getByText('1 line added from your note')).toBeVisible();
  const reads = vi.mocked(fetch).mock.calls.length;
  await act(async () => { await vi.advanceTimersByTimeAsync(9000); });
  expect(fetch).toHaveBeenCalledTimes(reads);
});

it.each([
  [{ ...quiet, added: 0 }, 'Updated from your note'],
  [{ ...quiet, added: 2 }, '2 lines added from your note'],
  [{ ...quiet, added: 2, failed: true }, 'Could not learn from your last note'],
])('says what the last note did: %o', async (learning, words) => {
  stored.learning = learning;
  render(<PreviewPhotoSettings />, { wrapper });
  expect(await screen.findByText(words)).toBeVisible();
  expect(screen.getAllByText(/your (last )?note$/)).toHaveLength(1);
});

it('says nothing about notes when none was used', async () => {
  render(<PreviewPhotoSettings />, { wrapper });
  await editor();
  expect(screen.queryByText(/your (last )?note$/)).not.toBeInTheDocument();
});

it('joins a change from a note to an open edit, then saves both', async () => {
  render(<PreviewPhotoSettings />, { wrapper });
  fireEvent.change(await editor(), { target: { value: 'Stand tall\nLook away\nMy line' } });
  stored = { lines: ['Stand tall', 'Relax the hands'], tuck: 'untucked', rev: 'two', learning: { ...quiet, added: 1 } };
  const save = screen.getByRole('button', { name: 'Save preview preferences' });
  fireEvent.click(save);
  expect(await screen.findByRole('alert')).toHaveTextContent('List changed. Check it and save again.');
  expect(await editor()).toHaveValue('Stand tall\nMy line\nRelax the hands');
  fireEvent.click(save);
  await waitFor(() => expect(stored.rev).toBe('two+'));
  expect(patches[1]).toEqual({ lines: ['Stand tall', 'My line', 'Relax the hands'], tuck: 'untucked', rev: 'two' });
  await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
});

it.each(['comment', 'redraw'] as const)('reads the preferences again after a %s note', async (kind) => {
  client.setQueryData(['preferences'], { preview_preferences: stored });
  const { result } = renderHook(() => useOutfitPreview('one'), { wrapper });
  await waitFor(() => expect(result.current.preview).toBeTruthy());
  await act(async () => {
    if (kind === 'comment') await result.current.saveComment('Great light', 'now');
    else await result.current.draw(true, 'Arms relaxed');
  });
  expect(client.getQueryState(['preferences'])?.isInvalidated).toBe(true);
});
