/// <reference types="vite/client" />
import { LightboxProvider } from '@/lib/lightbox-context';
import { act, fireEvent, render as testingRender, renderHook, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { AbstractIntlMessages } from 'next-intl';
import type { ComponentType, ReactElement, ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useOutfitPreview } from '@/lib/hooks/use-outfit-preview';
import { createQueryClient } from '@/lib/query-client';
import { queryKeys } from '@/lib/hooks/query-keys';
import { toast } from 'sonner';
vi.mock('sonner', () => ({ toast: { error: vi.fn() } }));
const translation = vi.hoisted(() => ({ locale: null as 'ja' | 'zh-CN' | 'zh-TW' | null }));
vi.mock('next-intl', async (original) => {
  const actual = await original<typeof import('next-intl')>();
  const catalogs = {
    ja: (await import('@/messages/ja/settings.json')).default,
    'zh-CN': (await import('@/messages/zh-CN/settings.json')).default,
    'zh-TW': (await import('@/messages/zh-TW/settings.json')).default,
  };
  return { ...actual, useTranslations: (namespace?: string) => {
    if (!translation.locale) return (key: string) => key;
    return actual.createTranslator<AbstractIntlMessages, string>({
      locale: translation.locale, namespace,
      messages: { settings: catalogs[translation.locale], common: { remove: 'remove', cancel: 'cancel', loading: 'loading' } },
    });
  } };
});

function frontInput(label: 'uploadAngle' | 'replaceAngle') {
  return within(screen.getByRole('group', { name: 'front' })).getByLabelText(label);
}


let client: QueryClient;
function render(ui: ReactElement) {
  return testingRender(ui, { wrapper: ({ children }) => <QueryClientProvider client={client}><LightboxProvider>{children}</LightboxProvider></QueryClientProvider> });
}

// Missing components render nothing, so these tests can also run against the base commit.
const modules = import.meta.glob('../components/{outfit-preview,preview-photo-settings}.tsx', { eager: true });
const OutfitPreview = (modules['../components/outfit-preview.tsx'] as { OutfitPreview?: ComponentType<{ outfitId: string; children?: ReactNode; detail?: boolean; autoDraw?: boolean; hasRealPhoto?: boolean; cardImageUrl?: string; cardImageIsPreview?: boolean }> } | undefined)?.OutfitPreview ?? (() => null);
const PreviewPhotoSettings = (modules['../components/preview-photo-settings.tsx'] as { PreviewPhotoSettings?: ComponentType } | undefined)?.PreviewPhotoSettings ?? (() => null);

const saved = { image_url: '/full.jpg', medium_url: '/medium.jpg', stale: false, created_at: '2026-10-24', comment: '' };
const response = (data: unknown, status = 200) => ({ ok: status < 400, status, json: async () => data });
beforeEach(() => { translation.locale = null; vi.mocked(toast.error).mockClear(); vi.mocked(fetch).mockReset(); client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } }); });
afterEach(() => { client.clear(); vi.useRealTimers(); window.history.replaceState(null, '', window.location.pathname); });

/** The Redraw dialog reads the pose setting; this answers it without a request. */
function knowPoseSetting() {
  client.setQueryDefaults(queryKeys.preferences, { staleTime: Infinity });
  client.setQueryData(queryKeys.preferences, { preview_preferences: { lines: [], tuck: 'outfit', pose: 'casual', rev: 'one' } });
}

it.each([false, true])('loads a saved preview on mount with stale=%s without drawing', async (stale) => {
  vi.mocked(fetch).mockResolvedValue(response({ ...saved, stale }) as Response);
  render(<OutfitPreview outfitId="one" />);
  expect(await screen.findByRole('img')).toHaveAttribute('src', saved.medium_url);
  expect(screen.queryByRole('button', { name: 'see' })).not.toBeInTheDocument();
  expect(Boolean(screen.queryByText('changed'))).toBe(stale);
  expect(screen.getByRole('button', { name: 'redraw' })).toBeVisible();
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch).toHaveBeenCalledWith('/api/v1/outfits/one/preview', expect.objectContaining({ method: 'GET' }));
});

it.each(['NO_PREVIEW', 'NO_PREVIEW_PHOTO'])('keeps the button after a missing preview: %s', async (detail) => {
  vi.mocked(fetch).mockResolvedValue(response({ detail }, 404) as Response);
  render(<OutfitPreview outfitId="one" />);
  await waitFor(() => expect(client.getQueryState(['outfit-preview', 'one'])?.fetchStatus).toBe('idle'));
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(screen.getByRole('button', { name: 'see' })).toBeEnabled();
  expect(screen.queryByRole('img')).not.toBeInTheDocument();
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  expect(vi.mocked(fetch).mock.calls.every(([, options]) => options?.method === 'GET')).toBe(true);
});

it('draws only after a missing saved preview and shows loading', async () => {
  let finish!: (value: Response) => void;
  vi.mocked(fetch).mockResolvedValueOnce(response({ detail: 'NO_PREVIEW' }, 404) as Response)
    .mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  render(<OutfitPreview outfitId="one" />);
  fireEvent.click(screen.getByText('see'));
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  expect(screen.getByRole('status')).toHaveTextContent('drawing');
  expect(screen.getByRole('button')).toBeDisabled();
  finish(response(saved) as Response);
  expect(await screen.findByRole('img')).toBeVisible();
  expect(fetch).toHaveBeenLastCalledWith('/api/v1/outfits/one/preview', expect.objectContaining({ method: 'POST' }));
});

it('redraws stale previews and preserves the old image on failure', async () => {
  vi.mocked(fetch).mockResolvedValueOnce(response({ ...saved, stale: true }) as Response)
    .mockResolvedValueOnce(response({ detail: 'PREVIEW_FAILED' }, 502) as Response);
  render(<OutfitPreview outfitId="one" />);
  fireEvent.click(screen.getByText('see'));
  fireEvent.click(await screen.findByText('redraw'));
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'redraw' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('failed');
  expect(screen.getByText('changed')).toBeVisible();
  expect(screen.getByRole('img')).toHaveAttribute('src', saved.medium_url);
  expect(fetch).toHaveBeenLastCalledWith('/api/v1/outfits/one/preview?regenerate=true', expect.objectContaining({ method: 'POST' }));
});

it('links to Settings when the reference photo is missing', async () => {
  vi.mocked(fetch).mockResolvedValueOnce(response({ detail: 'NO_PREVIEW' }, 404) as Response)
    .mockResolvedValueOnce(response({ detail: { code: 'NO_PREVIEW_PHOTO' } }, 409) as Response);
  render(<OutfitPreview outfitId="one" />);
  fireEvent.click(screen.getByText('see'));
  expect(await screen.findByText('addPhoto')).toHaveAttribute('href', '/dashboard/settings/preview#preview-photo');
});

it('reports a failed saved-preview read without drawing', async () => {
  vi.mocked(fetch).mockResolvedValue(response({}, 503) as Response);
  render(<OutfitPreview outfitId="one" />);
  fireEvent.click(screen.getByText('see'));
  expect(await screen.findByRole('alert')).toBeVisible();
  expect(fetch).toHaveBeenCalledTimes(1);
});

it('uploads, replaces, confirms removal and resets the file input', async () => {
  let photo: typeof saved | null = null;
  vi.mocked(fetch).mockImplementation(async (_url, options) => {
    if (options?.method === 'PUT') photo = saved;
    if (options?.method === 'DELETE') { photo = null; return response(null, 204) as Response; }
    return response(photo ?? { detail: 'NO_PREVIEW_PHOTO' }, photo ? 200 : 404) as Response;
  });
  render(<PreviewPhotoSettings />);
  fireEvent.click(screen.getByRole('button', { expanded: false }));
  const input = frontInput('uploadAngle');
  await waitFor(() => expect(input).toBeEnabled());
  const file = new File(['photo'], 'photo.jpg', { type: 'image/jpeg' });
  fireEvent.change(input, { target: { files: [file] } });
  expect(await screen.findByRole('img')).toBeVisible();
  expect(input).toHaveValue('');
  expect((vi.mocked(fetch).mock.calls.find(([, options]) => options?.body instanceof FormData)?.[1]?.body as FormData).get('image')).toEqual(file);
  fireEvent.change(frontInput('replaceAngle'), { target: { files: [file] } });
  await waitFor(() => expect(vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method === 'PUT')).toHaveLength(2));
  await waitFor(() => expect(screen.getByText('remove')).toBeEnabled());
  fireEvent.click(screen.getByText('remove'));
  expect(screen.getByText('confirm')).toBeVisible();
  expect(vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method === 'DELETE')).toHaveLength(0);
  fireEvent.click(screen.getByText('cancel'));
  expect(screen.queryByText('confirm')).not.toBeInTheDocument();
  fireEvent.click(screen.getByText('remove'));
  fireEvent.click(screen.getByText('remove'));
  await waitFor(() => expect(screen.queryByRole('img')).not.toBeInTheDocument());
  expect(fetch).toHaveBeenCalledWith('/api/v1/users/me/preview-photo', expect.objectContaining({ method: 'DELETE' }));
  expect(client.getQueryState(['preview-photo'])?.isInvalidated).toBe(false);
});

it('reports photo load and upload failures', async () => {
  vi.mocked(fetch).mockResolvedValue(response({}, 502) as Response);
  render(<PreviewPhotoSettings />);
  fireEvent.click(screen.getByRole('button', { expanded: false }));
  expect(await screen.findByRole('alert')).toBeVisible();
  fireEvent.change(frontInput('uploadAngle'), { target: { files: [new File(['bad'], 'bad.jpg')] } });
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  expect(screen.queryByRole('img')).not.toBeInTheDocument();
});

it('rejects an empty preview response', async () => {
  vi.mocked(fetch).mockResolvedValue(response({}) as Response);
  render(<OutfitPreview outfitId="one" />);
  fireEvent.click(screen.getByText('see'));
  expect(await screen.findByRole('alert')).toBeVisible();
  expect(screen.queryByRole('img')).not.toBeInTheDocument();
});

it('ignores an earlier outfit request after navigation', async () => {
  let finish!: (value: Response) => void;
  vi.mocked(fetch).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  const view = render(<OutfitPreview outfitId="one" />);
  fireEvent.click(screen.getByText('see'));
  await waitFor(() => expect(finish).toBeTypeOf('function'));
  view.rerender(<OutfitPreview outfitId="two" />);
  const json = vi.fn(async () => saved);
  await act(async () => { finish({ ...response(saved), json } as unknown as Response); });
  await waitFor(() => expect(json).toHaveBeenCalled());
  expect(screen.getByText('see')).toBeEnabled();
  expect(screen.queryByRole('img')).not.toBeInTheDocument();
});

it.each([{}, { detail: 'NOT_FOUND' }, { detail: { message: 'NO_PREVIEW' } }])('does not draw for unrelated 404: %j', async (data) => {
  vi.mocked(fetch).mockResolvedValue(response(data, 404) as Response);
  render(<OutfitPreview outfitId="one" />);
  fireEvent.click(screen.getByText('see'));
  expect(await screen.findByRole('alert')).toBeVisible();
  expect(fetch).toHaveBeenCalledTimes(1);
});

it.each(['NO_PREVIEW_PHOTO', { code: 'NO_PREVIEW_PHOTO' }, { error_code: 'NO_PREVIEW_PHOTO' }])('reads the exact missing-photo code: %j', async (detail) => {
  vi.mocked(fetch).mockResolvedValueOnce(response({ detail: 'NO_PREVIEW' }, 404) as Response)
    .mockResolvedValueOnce(response({ detail }, 409) as Response);
  render(<OutfitPreview outfitId="one" />);
  fireEvent.click(screen.getByText('see'));
  expect(await screen.findByText('addPhoto')).toBeVisible();
});

it('ignores error-code text in unrelated fields', async () => {
  vi.mocked(fetch).mockResolvedValue(response({ detail: { message: 'NO_PREVIEW_PHOTO' } }, 409) as Response);
  render(<OutfitPreview outfitId="one" />);
  fireEvent.click(screen.getByText('see'));
  expect(await screen.findByRole('alert')).toBeVisible();
  expect(screen.queryByText('addPhoto')).not.toBeInTheDocument();
});

it('sends only one draw for two synchronous clicks', async () => {
  let finish!: (value: Response) => void;
  vi.mocked(fetch).mockResolvedValueOnce(response({ detail: 'NO_PREVIEW' }, 404) as Response)
    .mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  render(<OutfitPreview outfitId="one" />);
  const button = screen.getByText('see');
  act(() => { button.click(); button.click(); });
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  finish(response(saved) as Response);
  expect(await screen.findByRole('img')).toBeVisible();
  expect(vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method === 'POST')).toHaveLength(1);
});

it.each([false, true])('polls an existing draw with timeout=%s', async (timeout) => {
  vi.useFakeTimers();
  vi.mocked(fetch).mockResolvedValueOnce(response({ detail: 'NO_PREVIEW' }, 404) as Response)
    .mockResolvedValueOnce(response({ detail: { error_code: 'PREVIEW_IN_PROGRESS' } }, 409) as Response)
    .mockResolvedValue(response(timeout ? { detail: 'NO_PREVIEW' } : saved, timeout ? 404 : 200) as Response);
  render(<OutfitPreview outfitId="one" />);
  await act(async () => { fireEvent.click(screen.getByText('see')); await vi.advanceTimersByTimeAsync(0); });
  expect(screen.getByRole('status')).toHaveTextContent('drawing');
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  await act(async () => { await vi.advanceTimersByTimeAsync(timeout ? 200_000 : 2000); });
  await act(async () => { await vi.advanceTimersByTimeAsync(1); });
  if (timeout) expect(screen.getByRole('alert')).toBeVisible();
  else expect(screen.getByRole('img')).toHaveAttribute('src', saved.medium_url);
  expect(vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method === 'POST')).toHaveLength(1);
});

it.each([504, 524, 'network', 'deadline'] as const)('recovers a redraw after a request interruption: %s', async (failure) => {
  const updated = { ...saved, created_at: '2026-10-30', medium_url: '/finished.jpg' };
  let reads = 0;
  vi.mocked(fetch).mockImplementation(async (_url, options) => {
    if (options?.method === 'POST') {
      if (failure === 'network') throw new TypeError('Network failed');
      if (failure === 'deadline') return new Promise<Response>((_resolve, reject) => {
        options.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true });
      });
      return response({}, failure) as Response;
    }
    return response(++reads < 3 ? saved : updated) as Response;
  });
  const { result } = renderHook(() => useOutfitPreview('one'), { wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider> });
  await waitFor(() => expect(result.current.preview).toEqual(saved));
  vi.useFakeTimers();
  let outcome!: Promise<boolean>;
  await act(async () => {
    outcome = result.current.draw(true, 'Looser sleeves');
    await vi.advanceTimersByTimeAsync(failure === 'deadline' ? 200_000 : 0);
    await vi.advanceTimersByTimeAsync(2000);
  });
  expect(reads).toBe(2);
  expect(result.current.preview).toEqual(saved);
  expect(result.current.pending).toBe(true);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(2000);
    expect(await outcome).toBe(true);
    await vi.advanceTimersToNextTimerAsync();
  });
  expect(result.current.preview).toEqual(updated);
  expect(result.current.error).toBe(false);
  expect(vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method === 'POST')).toHaveLength(1);
});

it('stops timeout recovery at the poll deadline', async () => {
  vi.mocked(fetch).mockImplementation(async (_url, options) => response(options?.method === 'POST' ? {} : saved, options?.method === 'POST' ? 524 : 200) as Response);
  const { result } = renderHook(() => useOutfitPreview('one'), { wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider> });
  await waitFor(() => expect(result.current.preview).toEqual(saved));
  vi.useFakeTimers();
  let outcome!: Promise<boolean>;
  await act(async () => { outcome = result.current.draw(true); await vi.advanceTimersByTimeAsync(200_000); });
  expect(await outcome).toBe(false);
  expect(result.current.preview).toEqual(saved);
  expect(result.current.error).toBe(true);
  expect(vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method === 'POST')).toHaveLength(1);
});

it('cancels timeout recovery on unmount', async () => {
  vi.mocked(fetch).mockImplementation(async (_url, options) => response(options?.method === 'POST' ? {} : saved, options?.method === 'POST' ? 504 : 200) as Response);
  const { result, unmount } = renderHook(() => useOutfitPreview('one'), { wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider> });
  await waitFor(() => expect(result.current.preview).toEqual(saved));
  vi.useFakeTimers();
  let outcome!: Promise<boolean>;
  await act(async () => { outcome = result.current.draw(true); await vi.advanceTimersByTimeAsync(0); });
  unmount();
  await act(async () => { await vi.advanceTimersByTimeAsync(200_000); });
  expect(await outcome).toBe(false);
  expect(fetch).toHaveBeenCalledTimes(2);
});

it('keeps failed removal open and clears its error after a successful upload', async () => {
  vi.mocked(fetch).mockImplementation(async (_url, options) => response(options?.method === 'DELETE' ? {} : saved, options?.method === 'DELETE' ? 502 : 200) as Response);
  render(<PreviewPhotoSettings />);
  fireEvent.click(screen.getByRole('button', { expanded: false }));
  await screen.findByRole('img');
  fireEvent.click(screen.getByText('remove'));
  fireEvent.click(screen.getByText('remove'));
  expect(await screen.findByRole('alert')).toBeVisible();
  expect(screen.getByText('confirm')).toBeVisible();
  expect(screen.getByText('cancel')).toBeEnabled();
  fireEvent.change(frontInput('replaceAngle'), { target: { files: [new File(['photo'], 'photo.jpg')] } });
  await waitFor(() => expect(screen.getByText('remove')).toBeEnabled());
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
});

it('stops polling on a read error', async () => {
  vi.useFakeTimers();
  vi.mocked(fetch).mockResolvedValueOnce(response({ detail: 'NO_PREVIEW' }, 404) as Response)
    .mockResolvedValueOnce(response({ detail: 'PREVIEW_IN_PROGRESS' }, 409) as Response)
    .mockResolvedValue(response({}, 503) as Response);
  render(<OutfitPreview outfitId="one" />);
  await act(async () => { fireEvent.click(screen.getByText('see')); await vi.advanceTimersByTimeAsync(0); });
  await act(async () => { await vi.advanceTimersByTimeAsync(2001); });
  expect(screen.getByRole('alert')).toBeVisible();
  await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
  expect(fetch).toHaveBeenCalledTimes(3);
});

it('invalidates preview and photo queries after replacing the photo', async () => {
  let replaced = false;
  vi.mocked(fetch).mockImplementation(async (_url, options) => {
    if (options?.method === 'PUT') replaced = true;
    return response(replaced ? { ...saved, image_url: '/new-photo', medium_url: '/new-medium' } : saved) as Response;
  });
  render(<><OutfitPreview outfitId="one" /><PreviewPhotoSettings /></>);
  fireEvent.click(screen.getByRole('button', { expanded: false }));
  fireEvent.click(screen.getByText('see'));
  expect(await screen.findByRole('img', { name: 'see' })).toBeVisible();
  const invalidate = vi.spyOn(client, 'invalidateQueries');
  fireEvent.change(frontInput('replaceAngle'), { target: { files: [new File(['photo'], 'photo.jpg')] } });
  await waitFor(() => expect(screen.getByRole('img', { name: 'title' })).toHaveAttribute('src', '/new-medium'));
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ['preview-photo'] });
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ['outfit-preview'] });
  await waitFor(() => expect(screen.getByRole('img', { name: 'see' })).toHaveAttribute('src', '/new-medium'));
});

it('guards two draw calls before React renders', async () => {
  const completions: ((value: Response) => void)[] = [];
  vi.mocked(fetch).mockImplementation(async (_url, options) => options?.method === 'POST'
    ? new Promise((resolve) => { completions.push(resolve); })
    : response({ detail: 'NO_PREVIEW' }, 404) as Response);
  const { result } = renderHook(() => useOutfitPreview('one'), { wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider> });
  let requests!: Promise<unknown>[];
  act(() => { requests = [result.current.draw(), result.current.draw()]; });
  await waitFor(() => expect(completions).toHaveLength(1));
  await act(async () => { completions.forEach((finish) => finish(response(saved) as Response)); await Promise.all(requests); });
  expect(vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method === 'POST')).toHaveLength(1);
});

it('waits for a new created_at when another regenerate is in progress', async () => {
  knowPoseSetting();
  vi.mocked(fetch).mockResolvedValueOnce(response({ ...saved, stale: true }) as Response)
    .mockResolvedValueOnce(response({ detail: 'PREVIEW_IN_PROGRESS' }, 409) as Response)
    .mockResolvedValueOnce(response(saved) as Response)
    .mockResolvedValue(response({ ...saved, created_at: '2026-10-25', medium_url: '/new-preview' }) as Response);
  render(<OutfitPreview outfitId="one" />);
  fireEvent.click(screen.getByText('see'));
  await screen.findByRole('img');
  fireEvent.click(screen.getByText('redraw'));
  vi.useFakeTimers();
  await act(async () => { fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'redraw' })); await vi.advanceTimersByTimeAsync(0); });
  await act(async () => { await vi.advanceTimersByTimeAsync(2001); });
  expect(screen.getByRole('status')).toHaveTextContent('drawing');
  expect(screen.getByRole('img')).toHaveAttribute('src', saved.medium_url);
  await act(async () => { await vi.advanceTimersByTimeAsync(2001); });
  expect(screen.getByRole('img')).toHaveAttribute('src', '/new-preview');
  expect(vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method === 'POST')).toHaveLength(1);
});

it.each(['photo', 'outfit'])('handles a %s read failure without a global toast', async (kind) => {
  client.clear();
  client = createQueryClient();
  vi.mocked(fetch).mockResolvedValue(response({ detail: 'Unavailable' }, 503) as Response);
  render(kind === 'photo' ? <PreviewPhotoSettings /> : <OutfitPreview outfitId="one" />);
  if (kind === 'outfit') fireEvent.click(screen.getByText('see'));
  else fireEvent.click(screen.getByRole('button', { expanded: false }));
  expect(await screen.findByRole('alert')).toBeVisible();
  expect(toast.error).not.toHaveBeenCalled();
});

it('cancels polling on unmount before another GET', async () => {
  vi.useFakeTimers();
  vi.mocked(fetch).mockResolvedValueOnce(response({ detail: 'NO_PREVIEW' }, 404) as Response)
    .mockResolvedValueOnce(response({ detail: 'PREVIEW_IN_PROGRESS' }, 409) as Response)
    .mockResolvedValue(response({ detail: 'NO_PREVIEW' }, 404) as Response);
  const view = render(<OutfitPreview outfitId="one" />);
  await act(async () => { fireEvent.click(screen.getByText('see')); await vi.advanceTimersByTimeAsync(2001); });
  expect(fetch).toHaveBeenCalledTimes(3);
  view.unmount();
  await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
  expect(fetch).toHaveBeenCalledTimes(3);
});

it('keeps stable photo URLs without an expiry refresh', async () => {
  vi.useFakeTimers();
  vi.mocked(fetch).mockResolvedValueOnce(response(saved) as Response)
    .mockResolvedValue(response({ ...saved, medium_url: '/renewed-url' }) as Response);
  render(<OutfitPreview outfitId="one" />);
  await act(async () => { fireEvent.click(screen.getByText('see')); await vi.advanceTimersByTimeAsync(1); });
  expect(screen.getByRole('img')).toHaveAttribute('src', saved.medium_url);
  await act(async () => { await vi.advanceTimersByTimeAsync(9 * 60_000 + 1); });
  expect(screen.getByRole('img')).toHaveAttribute('src', saved.medium_url);
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(vi.mocked(fetch).mock.calls.every(([, options]) => options?.method === 'GET')).toBe(true);
});

it('shows three angles and the photo in clothes, each with its own upload and removal', async () => {
  const photos: Record<string, typeof saved> = { front: saved };
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    const angle = new URL(String(url), 'https://test.local').searchParams.get('angle') ?? 'front';
    if (options?.method === 'PUT') photos[angle] = { ...saved, image_url: `/${angle}`, medium_url: `/${angle}-medium` };
    if (options?.method === 'DELETE') { delete photos[angle]; return response(null, 204) as Response; }
    return response({ ...photos.front, photos: { ...photos } }) as Response;
  });
  render(<PreviewPhotoSettings />);
  fireEvent.click(screen.getByRole('button', { expanded: false }));
  await screen.findByRole('img', { name: 'title' });
  expect(screen.getAllByRole('group')).toHaveLength(4);
  expect(within(screen.getByRole('group', { name: 'dressed' })).getByText('dressedGuidance')).toBeVisible();
  for (const angle of ['quarter', 'side', 'dressed']) {
    const input = within(screen.getByRole('group', { name: angle })).getByLabelText('uploadAngle');
    fireEvent.change(input, { target: { files: [new File(['photo'], `${angle}.jpg`)] } });
    expect(await screen.findByRole('img', { name: angle })).toHaveAttribute('src', `/${angle}-medium`);
    await waitFor(() => expect(input).toBeEnabled());
    expect(input).toHaveValue('');
    expect(fetch).toHaveBeenCalledWith(`/api/v1/users/me/preview-photo?angle=${angle}`, expect.objectContaining({ method: 'PUT' }));
  }
  const side = within(screen.getByRole('group', { name: 'side' }));
  fireEvent.click(side.getByText('remove'));
  expect(side.getByText('confirmAngle')).toBeVisible();
  fireEvent.click(side.getByText('remove'));
  await waitFor(() => expect(screen.queryByRole('img', { name: 'side' })).not.toBeInTheDocument());
  expect(screen.getByRole('img', { name: 'quarter' })).toBeVisible();
  expect(screen.getByRole('img', { name: 'title' })).toBeVisible();
  expect(fetch).toHaveBeenCalledWith('/api/v1/users/me/preview-photo?angle=side', expect.objectContaining({ method: 'DELETE' }));
});

it('leaves the photo in clothes out of the count of angles', async () => {
  translation.locale = 'ja';
  vi.mocked(fetch).mockResolvedValue(response({ photos: { front: saved, dressed: saved } }) as Response);
  render(<PreviewPhotoSettings />);
  expect(await screen.findByText('3方向中1方向を設定済み')).toBeVisible();
});

it('shows optional photos without a front photo', async () => {
  vi.mocked(fetch).mockResolvedValue(response({ photos: { side: saved } }) as Response);
  render(<PreviewPhotoSettings />);
  fireEvent.click(screen.getByRole('button', { expanded: false }));
  expect(await screen.findByRole('img', { name: 'side' })).toBeVisible();
  expect(frontInput('uploadAngle')).toBeEnabled();
  expect(screen.queryByRole('img', { name: 'title' })).not.toBeInTheDocument();
});

it.each([{}, { photos: {} }, { photos: { side: {} } }, { photos: { back: saved } }])('rejects malformed photo collections %j', async (data) => {
  vi.mocked(fetch).mockResolvedValue(response(data) as Response);
  render(<PreviewPhotoSettings />);
  fireEvent.click(screen.getByRole('button', { expanded: false }));
  expect(await screen.findByRole('alert')).toBeVisible();
  expect(screen.queryByRole('img')).not.toBeInTheDocument();
});


it.each([
  { locale: 'ja' as const, upload: '側面：写真をアップロード', replace: '正面：写真を変更' },
  { locale: 'zh-CN' as const, upload: '侧面：上传照片', replace: '正面：更换照片' },
  { locale: 'zh-TW' as const, upload: '側面：上傳照片', replace: '正面：更換照片' },
])('localizes angle upload and replace labels with ICU messages in $locale', async ({ locale, upload, replace }) => {
  translation.locale = locale;
  vi.mocked(fetch).mockResolvedValue(response({ photos: { front: saved } }) as Response);
  render(<PreviewPhotoSettings />);
  fireEvent.click(screen.getByRole('button', { expanded: false }));
  await screen.findByRole('img');
  for (const label of [upload, replace]) {
    expect(screen.getByText(label)).toBeVisible();
    expect(screen.getByLabelText(label)).toHaveAttribute('aria-label', label);
    expect(screen.getByLabelText(label)).toBeEnabled();
  }
});


it('sends the optional redraw note and resets it after cancel', async () => {
  knowPoseSetting();
  vi.mocked(fetch).mockResolvedValue(response(saved) as Response);
  render(<OutfitPreview outfitId="one" />);
  fireEvent.click(await screen.findByRole('button', { name: 'redraw' }));
  const note = screen.getByRole('textbox', { name: 'changeNote' });
  expect(note).toHaveAttribute('maxLength', '500');
  fireEvent.change(note, { target: { value: 'Looser sleeves' } });
  fireEvent.click(screen.getByRole('button', { name: 'cancel' }));
  expect(fetch).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('button', { name: 'redraw' }));
  expect(screen.getByRole('textbox')).toHaveValue('');
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Looser sleeves' } });
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'redraw' }));
  await waitFor(() => expect(fetch).toHaveBeenLastCalledWith('/api/v1/outfits/one/preview?regenerate=true', expect.objectContaining({ method: 'POST', body: JSON.stringify({ note: 'Looser sleeves', pose: 'casual' }) })));
});

it('confirms deletion and returns to See it on me', async () => {
  vi.mocked(fetch).mockResolvedValueOnce(response(saved) as Response).mockResolvedValue(response(null, 204) as Response);
  render(<OutfitPreview outfitId="one" />);
  fireEvent.click(await screen.findByRole('button', { name: 'delete' }));
  expect(screen.getByRole('dialog', { name: 'deleteConfirm' })).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: 'cancel' }));
  expect(fetch).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('button', { name: 'delete' }));
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'delete' }));
  expect(await screen.findByRole('button', { name: 'see' })).toBeVisible();
  expect(screen.queryByRole('img')).not.toBeInTheDocument();
  expect(fetch).toHaveBeenLastCalledWith('/api/v1/outfits/one/preview', expect.objectContaining({ method: 'DELETE' }));
});

it('keeps the saved preview when deletion fails', async () => {
  vi.mocked(fetch).mockResolvedValueOnce(response(saved) as Response).mockResolvedValue(response({ detail: 'PREVIEW_IN_PROGRESS' }, 409) as Response);
  render(<OutfitPreview outfitId="one" />);
  fireEvent.click(await screen.findByRole('button', { name: 'delete' }));
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'delete' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('failed');
  expect(screen.getByRole('img')).toBeVisible();
});


it('rejects a noted redraw conflict instead of adopting another draw', async () => {
  vi.mocked(fetch).mockResolvedValueOnce(response(saved) as Response)
    .mockResolvedValueOnce(response({ detail: 'PREVIEW_IN_PROGRESS' }, 409) as Response)
    .mockResolvedValue(response({ ...saved, created_at: 'another-draw', medium_url: '/another.jpg' }) as Response);
  const { result } = renderHook(() => useOutfitPreview('one'), { wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider> });
  await waitFor(() => expect(result.current.preview).toEqual(saved));
  vi.useFakeTimers();
  let outcome!: Promise<boolean>;
  await act(async () => { outcome = result.current.draw(true, 'Looser sleeves'); await vi.advanceTimersByTimeAsync(2001); });
  expect(await outcome).toBe(false);
  expect(result.current.conflict).toBe(true);
  expect(result.current.preview).toEqual(saved);
  expect(fetch).toHaveBeenCalledTimes(2);
});

it('restores the note dialog after a conflict and retries the same note', async () => {
  knowPoseSetting();
  vi.mocked(fetch).mockResolvedValueOnce(response(saved) as Response)
    .mockResolvedValueOnce(response({ detail: 'PREVIEW_IN_PROGRESS' }, 409) as Response)
    .mockResolvedValue(response({ ...saved, created_at: 'another-draw', medium_url: '/another.jpg' }) as Response);
  render(<OutfitPreview outfitId="one" />);
  fireEvent.click(await screen.findByRole('button', { name: 'redraw' }));
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Looser sleeves' } });
  vi.useFakeTimers();
  await act(async () => {
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'redraw' }));
    await vi.advanceTimersByTimeAsync(2001);
  });
  expect(screen.getByRole('dialog')).toBeVisible();
  expect(screen.getByRole('textbox')).toHaveValue('Looser sleeves');
  expect(screen.getByRole('alert')).toHaveTextContent('redrawConflict');
  expect(fetch).toHaveBeenCalledTimes(2);
  await act(async () => {
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'redraw' }));
    await vi.advanceTimersByTimeAsync(0);
  });
  const draws = vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method === 'POST');
  expect(draws).toHaveLength(2);
  expect(draws[1]).toEqual(['/api/v1/outfits/one/preview?regenerate=true', expect.objectContaining({ body: JSON.stringify({ note: 'Looser sleeves', pose: 'casual' }) })]);
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  expect(screen.getByRole('img')).toHaveAttribute('src', '/another.jpg');
});

it.each(['', 'Great fit'])('saves or clears a preview comment %s', async (note) => {
  vi.mocked(fetch).mockResolvedValue(response(saved) as Response);
  render(<OutfitPreview outfitId="one" />);
  fireEvent.click(await screen.findByRole('button', { name: 'comment' }));
  const dialog = screen.getByRole('dialog');
  const input = within(dialog).getByRole('textbox', { name: 'commentNote' });
  expect(input).toHaveAttribute('maxlength', '500');
  fireEvent.change(input, { target: { value: note } });
  vi.mocked(fetch).mockResolvedValue(response({ ...saved, comment: note }) as Response);
  fireEvent.click(within(dialog).getByRole('button', { name: 'save' }));
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  expect(screen.getByRole('button', { name: 'comment' })).not.toHaveAttribute('aria-pressed');
  if (note) expect(screen.getByText(note)).toBeVisible();
  expect(fetch).toHaveBeenCalledWith('/api/v1/outfits/one/preview/feedback', expect.objectContaining({ method: 'POST', body: JSON.stringify({ kind: 'comment', note, preview_created_at: saved.created_at }) }));
  fireEvent.click(screen.getByRole('button', { name: 'comment' }));
  expect(screen.getByRole('textbox', { name: 'commentNote' })).toHaveValue(note);
});

it('keeps the comment after a failed save', async () => {
  vi.mocked(fetch).mockResolvedValue(response(saved) as Response);
  render(<OutfitPreview outfitId="one" />);
  fireEvent.click(await screen.findByRole('button', { name: 'comment' }));
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Good fit' } });
  vi.mocked(fetch).mockResolvedValue(response({ detail: 'Failed' }, 500) as Response);
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'save' }));
  expect(await screen.findByRole('textbox', { name: 'commentNote' })).toHaveValue('Good fit');
  expect(await screen.findByText('failed')).toBeVisible();
});


it('retains the note and reports a stale preview when commenting from an older tab', async () => {
  vi.mocked(fetch).mockResolvedValue(response(saved) as Response);
  render(<OutfitPreview outfitId="one" />);
  fireEvent.click(await screen.findByRole('button', { name: 'comment' }));
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Good fit' } });
  vi.mocked(fetch).mockResolvedValue(response({ detail: 'PREVIEW_CHANGED' }, 409) as Response);
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'save' }));
  expect(await screen.findByText('commentChanged')).toBeVisible();
  expect(screen.queryByText('failed')).not.toBeInTheDocument();
  expect(screen.getByRole('textbox')).toHaveValue('Good fit');
  expect(fetch).toHaveBeenCalledWith('/api/v1/outfits/one/preview/feedback', expect.objectContaining({ body: JSON.stringify({ kind: 'comment', note: 'Good fit', preview_created_at: saved.created_at }) }));
});


it.each(['PREVIEW_CHANGED', 'PREVIEW_IN_PROGRESS', undefined])('keeps comment 409 outside the generic preview error: %s', async (detail) => {
  vi.mocked(fetch).mockResolvedValue(response(saved) as Response);
  render(<OutfitPreview outfitId="one" />);
  fireEvent.click(await screen.findByRole('button', { name: 'comment' }));
  vi.mocked(fetch).mockResolvedValue(response({ detail }, 409) as Response);
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'save' }));
  expect(await screen.findByRole('textbox', { name: 'commentNote' })).toBeVisible();
  expect(screen.queryByText('failed')).not.toBeInTheDocument();
});

it.each([
  [['clothes'], ['clothesChanged']],
  [['person'], ['personChanged']],
  [['clothes', 'person'], ['clothesChanged', 'personChanged']],
  [['unknown'], ['changed']],
  [[], []],
])('shows stale reasons %j', async (reasons, labels) => {
  vi.mocked(fetch).mockResolvedValue(response({ ...saved, stale: reasons.length > 0, stale_reasons: reasons }) as Response);
  render(<OutfitPreview outfitId="one" />);
  await screen.findByRole('img');
  for (const label of ['clothesChanged', 'personChanged', 'changed']) {
    expect(Boolean(screen.queryByText(label))).toBe(labels.includes(label));
  }
});

const outfitCatalogs = import.meta.glob('../messages/*/outfits.json', { eager: true, import: 'default' });
it.each(Object.entries(outfitCatalogs))('has stale labels in %s', (_path, catalog) => {
  const preview = (catalog as { preview: Record<string, string> }).preview;
  for (const key of ['clothesChanged', 'personChanged', 'changed']) {
    expect(preview[key]).toBeTruthy();
  }
  if (_path.includes('/en/')) {
    expect(preview.clothesChanged).toBe('Clothes changed');
    expect(preview.personChanged).toBe('Your photos or measurements changed');
    expect(preview.changed).toBe('Preview is out of date');
  }
});

it.each([
  [['clothes', 'person'], ['clothesChanged', 'personChanged']],
  [['unknown'], ['changed']],
])('places reason labels %j above wrapping actions', async (reasons, labels) => {
  vi.mocked(fetch).mockResolvedValue(response({ ...saved, stale: true, stale_reasons: reasons }) as Response);
  render(<OutfitPreview outfitId="one" />);
  await screen.findByRole('img');
  const reasonElements = labels.map(label => screen.getByText(label));
  const reasonContainer = reasonElements[0].parentElement!;
  const redraw = screen.getByRole('button', { name: 'redraw' });
  const actions = redraw.parentElement!;
  expect(reasonContainer).not.toBe(actions);
  expect(reasonContainer.children).toHaveLength(labels.length);
  for (const element of reasonElements) {
    expect(element.parentElement).toBe(reasonContainer);
    expect(element.tagName).toBe('P');
  }
  expect(reasonContainer.nextElementSibling).toBe(actions);
  expect(within(actions).getAllByRole('button')).toHaveLength(3);
  expect(actions).toHaveClass('flex-wrap');
});

it('labels previews made with older preferences', async () => {
  vi.mocked(fetch).mockResolvedValue(response({ ...saved, stale: true, stale_reasons: ['preferences'] }) as Response);
  render(<OutfitPreview outfitId="one" />);
  expect(await screen.findByText('preferencesChanged')).toBeVisible();
});

it('keeps the preview draft and original revision after a refetch and conflict', async () => {
  const initial = { lines: [], tuck: 'outfit', rev: 'original' };
  client.setQueryData(['preferences'], { preview_preferences: initial });
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    if (options?.method === 'PATCH') return response({ detail: 'Preferences changed' }, 409) as Response;
    if (String(url).endsWith('/preferences')) return response({ preview_preferences: initial }) as Response;
    return response({ detail: 'NO_PREVIEW_PHOTO' }, 404) as Response;
  });
  render(<PreviewPhotoSettings />);
  fireEvent.click(screen.getByRole('button', { expanded: false }));
  const editor = await screen.findByLabelText('preferences');
  fireEvent.change(editor, { target: { value: '  Loose fit  ' } });
  await act(async () => {
    client.setQueryData(['preferences'], { preview_preferences: { ...initial, rev: 'newer' } });
  });
  fireEvent.click(screen.getByRole('button', { name: 'savePreferences' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('saveConflict');
  expect(editor).toHaveValue('  Loose fit  ');
  const patch = vi.mocked(fetch).mock.calls.find(([, options]) => options?.method === 'PATCH');
  expect(JSON.parse(String(patch?.[1]?.body))).toEqual({ preview_preferences: { ...initial, lines: ['Loose fit'] } });
});

it('keeps the saved revision for an immediate second edit while refetch is pending', async () => {
  const initial = { lines: [], tuck: 'outfit', rev: 'original' };
  const savedPreferences = { preview_preferences: { ...initial, lines: ['Roomy sleeves'], rev: 'saved' } };
  let patches = 0;
  const pending = new Promise<Response>(() => {});
  client.setQueryData(['preferences'], { preview_preferences: initial });
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    if (options?.method === 'PATCH') { patches++; return response(savedPreferences) as Response; }
    if (String(url).endsWith('/preferences')) return patches ? pending : response({ preview_preferences: initial }) as Response;
    return response({ detail: 'NO_PREVIEW_PHOTO' }, 404) as Response;
  });
  render(<PreviewPhotoSettings />);
  fireEvent.click(screen.getByRole('button', { expanded: false }));
  const editor = await screen.findByLabelText('preferences');
  fireEvent.change(editor, { target: { value: 'Roomy sleeves' } });
  fireEvent.click(screen.getByRole('button', { name: 'savePreferences' }));
  await waitFor(() => expect(screen.getByRole('button', { name: 'savePreferences' })).toBeDisabled());
  expect(editor).toHaveValue('Roomy sleeves');
  expect(client.getQueryData(['preferences'])).toEqual(savedPreferences);
  fireEvent.change(editor, { target: { value: 'Long sleeves' } });
  fireEvent.click(screen.getByRole('button', { name: 'savePreferences' }));
  await waitFor(() => expect(patches).toBe(2));
  const requests = vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method === 'PATCH');
  expect(JSON.parse(String(requests[1][1]?.body)).preview_preferences).toEqual({ ...initial, lines: ['Long sleeves'], rev: 'saved' });
});


it.each([false, true])('keeps card content full width with a stale preview=%s', async (stale) => {
  vi.mocked(fetch).mockResolvedValue(response({ ...saved, stale, stale_reasons: ['preferences'] }) as Response);
  render(<OutfitPreview outfitId="one"><div data-testid="outfit-content">Textured Navy Outfit</div></OutfitPreview>);
  await screen.findByRole('img');
  const content = screen.getByTestId('outfit-content');
  expect(content.parentElement).not.toHaveClass('grid-cols-2');
  expect(content.parentElement).toHaveClass('space-y-3');
  expect(screen.getByRole('button', { name: 'redraw' }).parentElement).toHaveClass('flex-wrap');
  expect(screen.getByRole('button', { name: 'delete' })).toBeEnabled();
  expect(Boolean(screen.queryByText('preferencesChanged'))).toBe(stale);
});

it('preserves the responsive detail columns and wraps detail actions', async () => {
  vi.mocked(fetch).mockResolvedValue(response(saved) as Response);
  render(<OutfitPreview outfitId="one" detail><div data-testid="outfit-content">Outfit details</div></OutfitPreview>);
  await screen.findByRole('img');
  expect(screen.getByTestId('outfit-content').parentElement).toHaveClass('sm:grid-cols-2');
  expect(screen.getByRole('button', { name: 'redraw' }).parentElement).toHaveClass('flex-wrap');
});

it('preserves card content when a saved preview is removed', async () => {
  vi.mocked(fetch).mockImplementation(async (_url, options) => options?.method === 'DELETE'
    ? response(null, 204) as Response : response(saved) as Response);
  render(<OutfitPreview outfitId="one"><div data-testid="outfit-content">Textured Navy Outfit</div></OutfitPreview>);
  await screen.findByRole('img');
  fireEvent.click(screen.getByRole('button', { name: 'delete' }));
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'delete' }));
  await waitFor(() => expect(screen.queryByRole('img')).not.toBeInTheDocument());
  expect(screen.getByTestId('outfit-content')).toBeVisible();
  expect(screen.getByRole('button', { name: 'see' })).toBeEnabled();
});

it('purchase preview draws once on mount and not again on rerender', async () => {
  vi.mocked(fetch).mockImplementation(async (_url, options) => response(
    options?.method === 'POST' ? saved : { detail: 'NO_PREVIEW' },
    options?.method === 'POST' ? 200 : 404,
  ) as Response);
  const view = render(<OutfitPreview outfitId="one" autoDraw />);
  expect(await screen.findByRole('img')).toHaveAttribute('src', saved.medium_url);
  view.rerender(<OutfitPreview outfitId="one" autoDraw />);
  await waitFor(() => expect(client.isMutating()).toBe(0));
  expect(vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method === 'POST')).toHaveLength(1);
});


it('keeps saved photos unmounted until expanded and unmounts them again', async () => {
  vi.mocked(fetch).mockResolvedValue(response({ photos: { front: saved, side: saved } }) as Response);
  const { container } = render(<PreviewPhotoSettings />);
  await waitFor(() => expect(client.getQueryData(['preview-photo'])).toEqual({ front: saved, side: saved }));
  expect(screen.getByText('anglesSet')).toBeVisible();
  expect(container.querySelector('img')).toBeNull();
  await act(async () => { await client.refetchQueries({ queryKey: ['preview-photo'] }); });
  expect(container.querySelector('img')).toBeNull();
  expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes('/medium.jpg') || String(url).includes('/full.jpg'))).toBe(false);
  fireEvent.click(screen.getByRole('button', { expanded: false }));
  expect(screen.getAllByRole('img')).toHaveLength(2);
  fireEvent.click(screen.getByRole('button', { expanded: true }));
  expect(container.querySelector('img')).toBeNull();
});

it.each([true, false])('opens and scrolls to the photo hash on arrival=%s', async (arrival) => {
  const mountedAtScroll: boolean[] = [];
  const scroll = vi.fn(() => { mountedAtScroll.push(document.getElementById('preview-photo-content') !== null); });
  Element.prototype.scrollIntoView = scroll;
  window.history.replaceState(null, '', arrival ? '#preview-photo' : window.location.pathname);
  vi.mocked(fetch).mockResolvedValue(response(saved) as Response);
  render(<PreviewPhotoSettings />);
  if (!arrival) act(() => {
    window.history.replaceState(null, '', '#preview-photo');
    window.dispatchEvent(new HashChangeEvent('hashchange'));
  });
  expect(await screen.findByRole('img')).toBeVisible();
  expect(screen.getByRole('button', { expanded: true })).toBeVisible();
  expect(scroll).toHaveBeenCalled();
  expect(mountedAtScroll.every(Boolean)).toBe(true);
  window.history.replaceState(null, '', window.location.pathname);
});


it('keeps unsaved preview preferences mounted while photos hide and show', async () => {
  const initial = { lines: [], tuck: 'outfit', rev: 'original' };
  client.setQueryData(['preferences'], { preview_preferences: initial });
  vi.mocked(fetch).mockImplementation(async (url) => response(String(url).endsWith('/preferences')
    ? { preview_preferences: initial } : saved) as Response);
  render(<PreviewPhotoSettings />);
  fireEvent.click(screen.getByRole('button', { expanded: false }));
  const editor = await screen.findByLabelText('preferences');
  fireEvent.change(editor, { target: { value: 'Roomy sleeves' } });
  fireEvent.change(screen.getByLabelText('shirts'), { target: { value: 'untucked' } });
  fireEvent.click(screen.getByRole('button', { expanded: true }));
  expect(screen.getByLabelText('preferences')).toBe(editor);
  expect(editor).toHaveValue('Roomy sleeves');
  expect(screen.getByLabelText('shirts')).toHaveValue('untucked');
  fireEvent.click(screen.getByRole('button', { expanded: false }));
  expect(screen.getByLabelText('preferences')).toBe(editor);
  expect(editor).toHaveValue('Roomy sleeves');
  expect(screen.getByLabelText('shirts')).toHaveValue('untucked');
});


it('realigns the hash card after photo dimensions load', async () => {
  window.history.replaceState(null, '', '#preview-photo');
  const scroll = vi.fn();
  Element.prototype.scrollIntoView = scroll;
  vi.mocked(fetch).mockResolvedValue(response(saved) as Response);
  render(<PreviewPhotoSettings />);
  const image = await screen.findByRole('img');
  scroll.mockClear();
  fireEvent.load(image);
  expect(scroll).toHaveBeenCalled();
});

it('compares only after paid confirmation and submits the edited note with provenance', async () => {
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    if (String(url).endsWith('/compare')) return response({ note: 'Shorten the hem', call_id: 'comparison-id' }) as Response;
    return response(saved) as Response;
  });
  render(<OutfitPreview outfitId="one" hasRealPhoto />);
  fireEvent.click(await screen.findByRole('button', { name: 'compare' }));
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(screen.getByRole('heading', { name: 'compare' })).toBeVisible();
  expect(screen.getByText('comparePaid')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: 'confirm' }));
  const note = await screen.findByRole('textbox', { name: 'changeNote' });
  expect(note).toHaveValue('Shorten the hem');
  fireEvent.change(note, { target: { value: 'Shorten only the front hem' } });
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'redraw' }));
  await waitFor(() => expect(fetch).toHaveBeenLastCalledWith('/api/v1/outfits/one/preview?regenerate=true', expect.objectContaining({
    body: JSON.stringify({ note: 'Shorten only the front hem', comparison_call_id: 'comparison-id' }),
  })));
});

it.each([false, true])('hides comparison without both images: real photo=%s', async (hasRealPhoto) => {
  vi.mocked(fetch).mockResolvedValue(response(hasRealPhoto ? { detail: 'NO_PREVIEW' } : saved, hasRealPhoto ? 404 : 200) as Response);
  render(<OutfitPreview outfitId="one" hasRealPhoto={hasRealPhoto} />);
  await waitFor(() => expect(client.getQueryState(['outfit-preview', 'one'])?.fetchStatus).toBe('idle'));
  expect(screen.queryByRole('button', { name: 'compare' })).not.toBeInTheDocument();
});

it('offers comparison while the preview is collapsed behind the outfit photo', async () => {
  vi.mocked(fetch).mockResolvedValue(response(saved) as Response);
  render(<OutfitPreview outfitId="one" hasRealPhoto cardImageUrl="/my-photo.jpg" cardImageIsPreview={false} />);
  expect(await screen.findByRole('button', { name: 'compare' })).toBeVisible();
  expect(screen.getByRole('button', { name: 'show' })).toHaveAttribute('aria-expanded', 'false');
});

it('cancels comparison without a paid call', async () => {
  vi.mocked(fetch).mockResolvedValue(response(saved) as Response);
  render(<OutfitPreview outfitId="one" hasRealPhoto />);
  fireEvent.click(await screen.findByRole('button', { name: 'compare' }));
  fireEvent.click(screen.getByRole('button', { name: 'cancel' }));
  expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
  expect(fetch).toHaveBeenCalledTimes(1);
});

it('leaves no note on comparison failure and resets provenance for an ordinary redraw', async () => {
  let failComparison = true;
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    if (String(url).endsWith('/compare')) return response(failComparison ? { detail: 'COMPARISON_FAILED' } : { note: 'Shorten the hem', call_id: 'comparison-id' }, failComparison ? 502 : 200) as Response;
    return response(saved) as Response;
  });
  render(<OutfitPreview outfitId="one" hasRealPhoto />);
  fireEvent.click(await screen.findByRole('button', { name: 'compare' }));
  fireEvent.click(screen.getByRole('button', { name: 'confirm' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('comparisonFailed');
  expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  failComparison = false;
  fireEvent.click(screen.getByRole('button', { name: 'compare' }));
  fireEvent.click(screen.getByRole('button', { name: 'confirm' }));
  expect(await screen.findByRole('textbox')).toHaveValue('Shorten the hem');
  fireEvent.click(screen.getByRole('button', { name: 'cancel' }));
  fireEvent.click(screen.getByRole('button', { name: 'redraw' }));
  expect(screen.getByRole('textbox')).toHaveValue('');
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Different collar' } });
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'redraw' }));
  await waitFor(() => expect(fetch).toHaveBeenLastCalledWith('/api/v1/outfits/one/preview?regenerate=true', expect.objectContaining({ body: JSON.stringify({ note: 'Different collar' }) })));
});

it('shows a failed comparison beside the collapsed control', async () => {
  vi.mocked(fetch).mockImplementation(async (url) => response(String(url).endsWith('/compare') ? { detail: 'COMPARISON_FAILED' } : saved, String(url).endsWith('/compare') ? 502 : 200) as Response);
  render(<OutfitPreview outfitId="one" hasRealPhoto cardImageUrl="/real.jpg" cardImageIsPreview={false} />);
  fireEvent.click(await screen.findByRole('button', { name: 'compare' }));
  fireEvent.click(screen.getByRole('button', { name: 'confirm' }));
  expect(await screen.findByRole('alert')).toBeVisible();
});

it('clears comparison provenance after a failed redraw', async () => {
  let redraws = 0;
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    if (String(url).endsWith('/compare')) return response({ note: 'Shorten the hem', call_id: 'comparison-id' }) as Response;
    if (options?.method === 'POST') { redraws++; return response(redraws === 1 ? { detail: 'COMPARISON_CHANGED' } : saved, redraws === 1 ? 409 : 200) as Response; }
    return response(saved) as Response;
  });
  render(<OutfitPreview outfitId="one" hasRealPhoto />);
  fireEvent.click(await screen.findByRole('button', { name: 'compare' }));
  fireEvent.click(screen.getByRole('button', { name: 'confirm' }));
  await screen.findByRole('textbox');
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'redraw' }));
  expect(await screen.findByText('comparisonChanged')).toBeVisible();
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'redraw' }));
  await waitFor(() => expect(fetch).toHaveBeenLastCalledWith('/api/v1/outfits/one/preview?regenerate=true', expect.objectContaining({ body: JSON.stringify({ note: 'Shorten the hem' }) })));
});

it('says that a redraw failed while the AI preview section is closed', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    const old = { image_url: '/full.jpg', medium_url: '/medium.jpg', stale: false, created_at: 'first', comment: '' };
    const answers = (drawing: boolean) => vi.mocked(fetch).mockImplementation(async () => ({ ok: true, status: 200, json: async () => ({ ...old, drawing }) }) as Response);
    answers(true);
    render(<OutfitPreview outfitId="one" detail cardImageUrl="/medium.jpg" cardImageIsPreview />);
    await screen.findByRole('button', { name: 'show' });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    answers(false);
    await vi.advanceTimersByTimeAsync(2001);
    expect(await screen.findByText('failed')).toBeVisible();
    expect(screen.getByRole('button', { name: 'show' })).toHaveAttribute('aria-expanded', 'false');
  } finally { vi.useRealTimers(); }
});
