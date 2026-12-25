import type { ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useOutfitPreview } from '@/lib/hooks/use-outfit-preview';

const saved = { image_url: '/full.jpg', medium_url: '/medium.jpg', stale: false, created_at: 'first', comment: '', drawing: false };
const response = (data: unknown, status = 200) => ({ ok: status < 400, status, json: async () => data }) as Response;
const none = (drawing: boolean) => response({ detail: drawing ? { code: 'NO_PREVIEW', drawing } : 'NO_PREVIEW' }, 404);

let client: QueryClient;
let answer: () => Response;
let finish: (value: Response) => void;
beforeEach(() => {
  vi.useFakeTimers();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  answer = () => none(false);
  vi.mocked(fetch).mockReset().mockImplementation(async (_url, options) => (
    options?.method === 'POST' ? new Promise((resolve) => { finish = resolve; }) : answer()
  ));
});
afterEach(() => { client.clear(); vi.useRealTimers(); });

const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
const screenOf = () => renderHook(() => useOutfitPreview('one'), { wrapper });
const wait = (milliseconds = 1) => act(async () => { await vi.advanceTimersByTimeAsync(milliseconds); });
const posts = () => vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method === 'POST').length;

it('follows a drawing it did not start until the picture is there', async () => {
  answer = () => none(true);
  const { result } = screenOf();
  await wait();
  expect(result.current).toMatchObject({ preview: null, drawing: true, pending: true });
  const invalidate = vi.spyOn(client, 'invalidateQueries');
  answer = () => response(saved);
  await wait(2001);
  expect(result.current).toMatchObject({ preview: saved, drawing: false, error: false });
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ['outfit', 'one'] });
  const reads = vi.mocked(fetch).mock.calls.length;
  await wait(10_000);
  expect(fetch).toHaveBeenCalledTimes(reads);
  expect(posts()).toBe(0);
});

it('keeps the old picture during a redraw and says when it came to nothing', async () => {
  answer = () => response({ ...saved, drawing: true });
  const { result } = screenOf();
  await wait();
  expect(result.current).toMatchObject({ drawing: true, error: false });
  expect(result.current.preview?.created_at).toBe('first');
  answer = () => response(saved);
  await wait(2001);
  expect(result.current).toMatchObject({ preview: saved, drawing: false, error: true });
});

it('waits for a running drawing instead of asking for another', async () => {
  answer = () => none(true);
  const { result } = screenOf();
  await wait();
  let outcome!: Promise<boolean>;
  await act(async () => { outcome = result.current.draw(); await vi.advanceTimersByTimeAsync(1); });
  answer = () => response(saved);
  await wait(2001);
  expect(await outcome).toBe(true);
  expect(result.current.preview).toEqual(saved);
  expect(posts()).toBe(0);
});

it('shows one drawing on two screens and sends one request', async () => {
  const first = screenOf();
  const second = screenOf();
  await wait();
  await act(async () => {
    void first.result.current.draw();
    expect(await second.result.current.draw()).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
  });
  expect([first, second].map(({ result }) => result.current.drawing)).toEqual([true, true]);
  await act(async () => { finish(response(saved)); await vi.advanceTimersByTimeAsync(1); });
  expect([first, second].map(({ result }) => result.current)).toMatchObject([{ preview: saved, drawing: false }, { preview: saved, drawing: false }]);
  expect(posts()).toBe(1);
});

it('goes on showing the drawing on the other screen, and on a return, after its own screen closed', async () => {
  const first = screenOf();
  const second = screenOf();
  await wait();
  await act(async () => { void first.result.current.draw(); await vi.advanceTimersByTimeAsync(1); });
  answer = () => none(true);
  first.unmount();
  await wait();
  expect(second.result.current.drawing).toBe(true);
  second.unmount();
  const back = screenOf();
  await wait();
  expect(back.result.current.drawing).toBe(true);
  answer = () => response(saved);
  await wait(2001);
  expect(back.result.current.preview).toEqual(saved);
  expect(posts()).toBe(1);
});

it('follows a redraw started elsewhere when asked for the picture', async () => {
  answer = () => response({ ...saved, drawing: true });
  const { result } = screenOf();
  await act(async () => { expect(await result.current.draw()).toBe(true); });
  await wait();
  expect(result.current).toMatchObject({ drawing: true, pending: true });
  expect(result.current.preview?.created_at).toBe('first');
  // Longer than one request may take: the server still says that it draws.
  await wait(210_000);
  expect(result.current).toMatchObject({ drawing: true, error: false });
  answer = () => response({ ...saved, created_at: 'second' });
  await wait(2001);
  expect(result.current).toMatchObject({ drawing: false, error: false });
  expect(result.current.preview?.created_at).toBe('second');
  expect(posts()).toBe(0);
});

it('says that a drawing it followed ended without a picture', async () => {
  answer = () => response({ ...saved, drawing: true });
  const { result } = screenOf();
  await wait();
  expect(result.current).toMatchObject({ drawing: true, drawingFailed: false });
  answer = () => response(saved);
  await wait(2001);
  expect(result.current).toMatchObject({ drawing: false, drawingFailed: true, error: true });
});

it.each([
  ['the outfit is gone', 404, 'Outfit not found', false],
  ['the outfit holds other pieces', 409, 'PREVIEW_PIECES_CHANGED', true],
])('stops following a drawing when %s', async (_name, status, detail, piecesChanged) => {
  answer = () => none(true);
  const { result } = screenOf();
  await wait();
  answer = () => response({ detail }, status);
  await wait(2001);
  expect(result.current).toMatchObject({ drawing: false, pending: false, error: true, piecesChanged });
  const reads = vi.mocked(fetch).mock.calls.length;
  await wait(10_000);
  expect(fetch).toHaveBeenCalledTimes(reads);
});

const unreachable = () => { throw new TypeError('Network failed'); };

it.each([['a network drop', unreachable], ['a busy server', () => response({}, 503)]])('keeps following a drawing through %s', async (_name, broken) => {
  answer = () => none(true);
  const { result } = screenOf();
  await wait();
  answer = broken;
  await wait(8001);
  expect(result.current).toMatchObject({ drawing: true, error: false });
  answer = () => response(saved);
  await wait(2001);
  expect(result.current).toMatchObject({ preview: saved, drawing: false, error: false });
});

it('gives up on a drawing when every read fails', async () => {
  answer = () => response({ ...saved, drawing: true });
  const { result } = screenOf();
  await wait();
  answer = () => response({}, 503);
  await wait(30_000);
  expect(result.current).toMatchObject({ drawing: false, drawingFailed: false, pending: false, error: true });
  expect(result.current.preview?.created_at).toBe('first');
  const reads = vi.mocked(fetch).mock.calls.length;
  await wait(10_000);
  expect(fetch).toHaveBeenCalledTimes(reads);
});

it('keeps the failure of a followed drawing until the next try', async () => {
  answer = () => response({ ...saved, drawing: true });
  const { result } = screenOf();
  await wait();
  answer = () => response(saved);
  await wait(2001);
  expect(result.current.error).toBe(true);
  await act(async () => { await client.refetchQueries({ queryKey: ['outfit-preview', 'one'] }); });
  await wait();
  expect(result.current.error).toBe(true);
  await act(async () => { void result.current.draw(true); await vi.advanceTimersByTimeAsync(1); });
  expect(result.current).toMatchObject({ drawing: true, error: false });
  await act(async () => { finish(response({ ...saved, created_at: 'second' })); await vi.advanceTimersByTimeAsync(1); });
  expect(result.current).toMatchObject({ drawing: false, error: false });
});

it('drops the failure when a new picture turns up', async () => {
  answer = () => none(true);
  const { result } = screenOf();
  await wait();
  answer = () => none(false);
  await wait(2001);
  expect(result.current.error).toBe(true);
  answer = () => response(saved);
  await act(async () => { await client.refetchQueries({ queryKey: ['outfit-preview', 'one'] }); });
  await wait();
  expect(result.current).toMatchObject({ preview: saved, error: false });
});
