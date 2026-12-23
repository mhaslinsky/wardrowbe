import { focusManager, QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useRateHistoryOutfit } from '@/lib/hooks/use-history';

type Sent = { rating: number | null; keepalive?: boolean; answer: () => void };
let sent: Sent[];

beforeEach(() => {
  sent = [];
  vi.stubGlobal('fetch', vi.fn((_url: string, init: RequestInit) => new Promise((resolve) => {
    sent.push({ ...JSON.parse(init.body as string), keepalive: init.keepalive, answer: () => resolve({ ok: true }) });
  })));
});

afterEach(() => {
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
