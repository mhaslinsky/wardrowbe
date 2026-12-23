import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import WardrobePage from '@/app/dashboard/wardrobe/page';
import { TopNav } from '@/components/top-nav';

const state = vi.hoisted(() => ({
  pathname: '/dashboard/wardrobe',
  params: new URLSearchParams(),
  push: vi.fn(),
  replace: vi.fn(),
}));
vi.mock('next/navigation', () => ({
  usePathname: () => state.pathname,
  useRouter: () => ({ push: state.push, replace: state.replace, prefetch: vi.fn(), back: vi.fn() }),
  useSearchParams: () => state.params,
}));
vi.mock('@/lib/api', () => ({
  api: {
    get: vi.fn().mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20, has_more: false }),
    post: vi.fn(),
  },
  setAccessToken: vi.fn(),
  getAccessToken: () => null,
  API_BASE_PATH: '/api/v1',
  ApiError: class extends Error {},
}));

beforeEach(() => {
  state.pathname = '/dashboard/wardrobe';
  state.params = new URLSearchParams();
  state.replace.mockClear();
  state.push.mockClear();
});

it('focuses the box without a new history entry when Search is pressed on the closet', () => {
  render(<><input id="closet-search" /><TopNav /></>);
  // fireEvent returns false when the default, following the link, was prevented.
  expect(fireEvent.click(screen.getByRole('link', { name: 'search' }))).toBe(false);
  expect(document.activeElement).toBe(document.getElementById('closet-search'));
});

it.each([
  ['Ctrl', { ctrlKey: true }],
  ['Cmd', { metaKey: true }],
  ['Shift', { shiftKey: true }],
  ['Alt or Option', { altKey: true }],
  ['the middle button', { button: 1 }],
])('leaves a click with %s to the browser, on the closet too', (_name, click) => {
  render(<><input id="closet-search" /><TopNav /></>);
  const followed = vi.fn((event: Event) => {
    const prevented = event.defaultPrevented;
    event.preventDefault();
    return prevented;
  });
  window.addEventListener('click', followed, { once: true });
  fireEvent.click(screen.getByRole('link', { name: 'search' }), click);
  expect(followed).toHaveReturnedWith(false);
  expect(document.activeElement).not.toBe(document.getElementById('closet-search'));
});

it('leaves the link to navigate from another page', () => {
  state.pathname = '/dashboard/history';
  render(<TopNav />);
  const followed = vi.fn((event: Event) => {
    const prevented = event.defaultPrevented;
    event.preventDefault();
    return prevented;
  });
  window.addEventListener('click', followed, { once: true });
  fireEvent.click(screen.getByRole('link', { name: 'search' }));
  expect(followed).toHaveReturnedWith(false);
});

it('replaces the arriving address, so one Back returns to the page before', async () => {
  state.params = new URLSearchParams('find=1');
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><WardrobePage /></QueryClientProvider>);
  await waitFor(() => expect(state.replace).toHaveBeenCalledWith('/dashboard/wardrobe', { scroll: false }));
  expect(state.push).not.toHaveBeenCalled();
  expect(document.activeElement).toBe(document.getElementById('closet-search'));
});
