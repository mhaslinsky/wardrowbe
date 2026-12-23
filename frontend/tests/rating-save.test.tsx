import { focusManager, QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ratingSaves, useRateHistoryOutfit } from '@/lib/hooks/use-history';
import { queryKeys } from '@/lib/hooks/query-keys';
import { useLatestRating } from '@/lib/hooks/use-latest-rating';
import { useDismissDaySuggestion } from '@/lib/hooks/use-day-outfits';
import { api } from '@/lib/api';

type Sent = { rating: number | null; keepalive?: boolean; answer: (ok?: boolean) => void };
let sent: Sent[];

beforeEach(() => {
  sent = [];
  vi.stubGlobal('fetch', vi.fn((_url: string, init: RequestInit) => new Promise((resolve) => {
    sent.push({ ...JSON.parse(init.body as string), keepalive: init.keepalive, answer: (ok = true) => resolve({ ok }) });
  })));
});

afterEach(async () => {
  // Savers outlive their page, so each test answers what it left running.
  await waitFor(async () => {
    await act(async () => { sent.forEach((request) => request.answer()); });
    expect(ratingSaves()).toBeNull();
  });
  vi.restoreAllMocks();
  focusManager.setFocused(undefined);
  vi.unstubAllGlobals();
});

async function rateTwice() {
  const client = new QueryClient();
  client.mount();
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  const { result } = renderHook(() => useRateHistoryOutfit('one'), { wrapper });
  act(() => { result.current.mutate(2); });
  await waitFor(() => expect(sent).toHaveLength(1));
  act(() => { result.current.mutate(4); });
  await waitFor(() => expect(client.isMutating()).toBe(2));
  return client;
}

it('sends the second rating after the first, even with the tab hidden, and only once', async () => {
  const client = await rateTwice();
  act(() => { focusManager.setFocused(false); });
  await act(async () => { sent[0].answer(); });
  await waitFor(() => expect(sent.map((request) => request.rating)).toEqual([2, 4]));
  await act(async () => { sent[1].answer(); });
  act(() => { focusManager.setFocused(true); });
  await waitFor(() => expect(client.isMutating()).toBe(0));
  expect(sent).toHaveLength(2);
});

it('sends the waiting rating with keepalive when the page is left', async () => {
  await rateTwice();
  act(() => { window.dispatchEvent(new Event('pagehide')); });
  expect(sent[1]).toMatchObject({ rating: 4, keepalive: true });
});

// The stars as a page shows them. Each test takes its own outfit, as a save outlives its page.
function stars(outfitId: string, rereads = false) {
  const client = new QueryClient();
  client.mount();
  let reads = 0;
  const failed = vi.fn();
  // The choices the saver has taken, which happens some time after they are made.
  const taken: (number | null)[] = [];
  const cache = client.getMutationCache();
  const build = cache.build.bind(cache);
  cache.build = ((...args: Parameters<typeof build>) => {
    const mutation = build(...args);
    const send = mutation.options.mutationFn as unknown as (variables: number) => Promise<unknown>;
    mutation.options.mutationFn = (variables: unknown) => {
      const saving = send(variables as number);
      taken.push(variables as number);
      return saving;
    };
    return mutation;
  }) as typeof cache.build;
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  const view = renderHook(() => {
    // The first read answers; the one after a save does not, unless the test needs it to.
    const saved = useQuery({ queryKey: queryKeys.everyOutfit, queryFn: () => (++reads === 1 || rereads ? Promise.resolve(1) : new Promise<number>(() => {})) });
    return useLatestRating(outfitId, saved.data ?? null, failed);
  }, { wrapper });
  const rate = (rating: number) => act(() => { void view.result.current.save(rating); });
  const reached = (...ratings: number[]) => waitFor(() => expect(taken).toEqual(ratings));
  const never = () => {
    const post = vi.spyOn(api, 'post').mockResolvedValue({});
    const dismiss = renderHook(() => useDismissDaySuggestion(), { wrapper });
    act(() => { dismiss.result.current.mutate({ suggestionId: 's1', action: 'never' }); });
    return post;
  };
  return { view, rate, failed, reached, client, never, reads: () => reads };
}
const values = () => sent.map((request) => request.rating);
const leave = () => act(() => { window.dispatchEvent(new Event('pagehide')); });

it('shows the older rating when a newer save fails after it', async () => {
  const { view, rate, failed } = stars('newer-fails');
  await waitFor(() => expect(view.result.current.rating).toBe(1));
  rate(2);
  await waitFor(() => expect(sent).toHaveLength(1));
  rate(4);
  await act(async () => { sent[0].answer(); });
  await waitFor(() => expect(values()).toEqual([2, 4]));
  await act(async () => { sent[1].answer(false); });
  await waitFor(() => expect(failed).toHaveBeenCalledTimes(1));
  expect(view.result.current.rating).toBe(2);
});

it('sends the waiting rating when the first save fails in a hidden tab', async () => {
  const { rate, failed } = stars('first-fails');
  rate(2);
  await waitFor(() => expect(sent).toHaveLength(1));
  rate(4);
  act(() => { focusManager.setFocused(false); });
  await act(async () => { sent[0].answer(false); });
  await waitFor(() => expect(values()).toEqual([2, 4]));
  await act(async () => { sent[1].answer(); });
  expect(failed).not.toHaveBeenCalled();
});

it('sends a rating chosen during the reread at once, so leaving keeps it', async () => {
  const { view, rate } = stars('reread');
  await waitFor(() => expect(view.result.current.rating).toBe(1));
  rate(2);
  await waitFor(() => expect(sent).toHaveLength(1));
  await act(async () => { sent[0].answer(); });
  rate(4);
  await waitFor(() => expect(values()).toEqual([2, 4]));
  act(() => { window.dispatchEvent(new Event('pagehide')); });
  expect(sent).toHaveLength(2);
});

it('sends the choice once more, alone, after leaving made two requests overlap', async () => {
  const { rate, reached, client } = stars('back', true);
  rate(2);
  await waitFor(() => expect(sent).toHaveLength(1));
  rate(4);
  await reached(2, 4);
  act(() => { window.dispatchEvent(new Event('pagehide')); });
  expect(values()).toEqual([2, 4]);
  act(() => { window.dispatchEvent(new Event('pageshow')); });
  act(() => { window.dispatchEvent(new Event('pagehide')); });
  act(() => { window.dispatchEvent(new Event('pageshow')); });
  await act(async () => { sent[0].answer(); });
  await act(async () => { sent[1].answer(); });
  await waitFor(() => expect(values()).toEqual([2, 4, 4]));
  await act(async () => { sent[2].answer(); });
  await waitFor(() => expect(client.isMutating()).toBe(0));
  expect(values()).toEqual([2, 4, 4]);
});

it('sends the saved rating again on leaving when another one is on its way', async () => {
  const { rate, reached } = stars('again', true);
  rate(2);
  await waitFor(() => expect(sent).toHaveLength(1));
  rate(4);
  await reached(2, 4);
  await act(async () => { sent[0].answer(); });
  await waitFor(() => expect(values()).toEqual([2, 4]));
  rate(2);
  await reached(2, 4, 2);
  leave();
  expect(values()).toEqual([2, 4, 2]);
  expect(sent[2].keepalive).toBe(true);
});

it('sends the last choice last after a page that was left comes back', async () => {
  const { rate, reached } = stars('returned', true);
  rate(2);
  await waitFor(() => expect(sent).toHaveLength(1));
  rate(4);
  await reached(2, 4);
  leave();
  expect(values()).toEqual([2, 4]);
  rate(2);
  await reached(2, 4, 2);
  await act(async () => { sent[0].answer(); });
  await act(async () => { sent[1].answer(); });
  await waitFor(() => expect(values()).toEqual([2, 4, 2]));
});

it('sends a rating again when its answer was lost', async () => {
  const { rate, reached } = stars('lost', true);
  rate(2);
  await waitFor(() => expect(sent).toHaveLength(1));
  rate(4);
  await reached(2, 4);
  leave();
  await act(async () => { sent[1].answer(false); });
  rate(4);
  await reached(2, 4, 4);
  await act(async () => { sent[0].answer(); });
  await waitFor(() => expect(values()).toEqual([2, 4, 4]));
});

it('holds a new value until the request sent on leaving has ended too', async () => {
  const { rate, reached, client } = stars('both', true);
  rate(2);
  await waitFor(() => expect(sent).toHaveLength(1));
  rate(4);
  await reached(2, 4);
  leave();
  rate(2);
  await reached(2, 4, 2);
  await act(async () => { sent[0].answer(); });
  expect(values()).toEqual([2, 4]);
  expect(client.isMutating()).toBe(3);
  await act(async () => { sent[1].answer(false); });
  await waitFor(() => expect(values()).toEqual([2, 4, 2]));
});

it('ends on a choice sent alone when an earlier one was chosen again during the overlap', async () => {
  const { rate, reached, client } = stars('overlap', true);
  rate(2);
  await waitFor(() => expect(sent).toHaveLength(1));
  rate(4);
  await reached(2, 4);
  leave();
  rate(5);
  await reached(2, 4, 5);
  rate(4);
  await reached(2, 4, 5, 4);
  await act(async () => { sent[1].answer(); });
  await act(async () => { sent[0].answer(); });
  await waitFor(() => expect(values()).toEqual([2, 4, 4]));
  await act(async () => { sent[2].answer(); });
  await waitFor(() => expect(client.isMutating()).toBe(0));
  expect(values()).toEqual([2, 4, 4]);
});

// Both requests of an overlap are out: a 2, then the 4 sent on leaving.
async function overlap(outfitId: string) {
  const page = stars(outfitId, true);
  page.rate(2);
  await waitFor(() => expect(sent).toHaveLength(1));
  page.rate(4);
  await page.reached(2, 4);
  leave();
  return page;
}

it('sends the wanted rating alone when the last of two overlapping requests fails', async () => {
  const { rate, reached, failed, client } = await overlap('overlap-last-fails');
  rate(2);
  await reached(2, 4, 2);
  await act(async () => { sent[1].answer(false); });
  await act(async () => { sent[0].answer(false); });
  await waitFor(() => expect(values()).toEqual([2, 4, 2]));
  await act(async () => { sent[2].answer(); });
  await waitFor(() => expect(client.isMutating()).toBe(0));
  expect(failed).not.toHaveBeenCalled();
});

it('reads the outfit again when the rating sent after an overlap fails', async () => {
  const { failed, reads } = await overlap('overlap-resend-fails');
  await act(async () => { sent[0].answer(); });
  await act(async () => { sent[1].answer(); });
  await waitFor(() => expect(values()).toEqual([2, 4, 4]));
  const before = reads();
  await act(async () => { sent[2].answer(false); });
  await waitFor(() => expect(failed).toHaveBeenCalledTimes(1));
  await waitFor(() => expect(reads()).toBeGreaterThan(before));
});

it('sends Never after the rating that settles an overlap', async () => {
  const { never } = await overlap('never-overlap');
  const post = never();
  await act(async () => { sent[0].answer(); });
  await act(async () => { sent[1].answer(); });
  await waitFor(() => expect(values()).toEqual([2, 4, 4]));
  expect(post).not.toHaveBeenCalled();
  await act(async () => { sent[2].answer(); });
  await waitFor(() => expect(post).toHaveBeenCalledWith('/suggestions/s1/never'));
});

it.each([true, false])('sends Never after a running rating has ended (saved: %s)', async (saved) => {
  const { rate, never } = stars(`never-one-${saved}`);
  rate(2);
  await waitFor(() => expect(sent).toHaveLength(1));
  const post = never();
  await act(async () => {});
  expect(post).not.toHaveBeenCalled();
  await act(async () => { sent[0].answer(saved); });
  await waitFor(() => expect(post).toHaveBeenCalledWith('/suggestions/s1/never'));
});

it('sends Never at once when no rating is being saved', async () => {
  const post = stars('never-idle').never();
  await act(async () => {});
  expect(post).toHaveBeenCalledWith('/suggestions/s1/never');
});
