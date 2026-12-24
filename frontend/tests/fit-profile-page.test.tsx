import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import FitProfilePage from '@/app/dashboard/fit-profile/page';
import { ApiError } from '@/lib/api';
import { forgetAutosaves } from '@/lib/hooks/use-autosave-fields';

const state = vi.hoisted(() => ({ get: vi.fn(), patch: vi.fn(), profile: { id: 'me', body_measurements: {} } }));
vi.mock('@/lib/api', async (original) => ({ ...await original<typeof import('@/lib/api')>(), api: state }));
vi.mock('@/lib/hooks/use-user', () => ({
  useUserProfile: () => ({ data: state.profile, isLoading: false }),
  useUpdateUserProfile: () => ({ mutateAsync: vi.fn() }),
}));

beforeEach(() => {
  state.get.mockReset().mockResolvedValue({ rev: 'existing', brand_sizes: [], skip_list: [], neck: null, sleeve: null, thigh: null, reference_garment: 'Saved shirt' });
  state.patch.mockReset().mockImplementation(async (_path, profile) => ({ ...profile, rev: 'saved' }));
});
afterEach(() => {
  forgetAutosaves();
  window.history.replaceState(null, '', '/');
});

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={client}><FitProfilePage /></QueryClientProvider>);
  return screen.findByLabelText('referenceGarment');
}

it('loads the saved profile and saves edits from its own page', async () => {
  const reference = await renderPage();
  expect(reference).toHaveValue('Saved shirt');
  fireEvent.change(reference, { target: { value: 'Updated shirt' } });
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  await waitFor(() => expect(state.patch).toHaveBeenCalledWith('/users/me/preferences/fit-profile', expect.objectContaining({ rev: 'existing', reference_garment: 'Updated shirt' })));
});

it('never says Saved while the fit profile is unsaved or failed', async () => {
  const reference = await renderPage();
  expect(screen.getByText('autosave.saved')).toBeInTheDocument();
  fireEvent.change(reference, { target: { value: 'Updated shirt' } });
  expect(screen.queryByText('autosave.saved')).not.toBeInTheDocument();

  let fail!: (error: Error) => void;
  state.patch.mockImplementationOnce(() => new Promise((_resolve, reject) => { fail = reject; }));
  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  expect(await screen.findByText('autosave.saving')).toBeInTheDocument();
  await act(async () => { fail(new ApiError('offline', 500, null)); });
  expect(await screen.findByText('autosave.error')).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: 'save' }));
  expect(await screen.findByText('autosave.saved')).toBeInTheDocument();
});

it.each([['#fit-profile', 1], ['', 0]])('opens at the fit profile only when the address names it (%s)', async (hash, times) => {
  const scroll = vi.fn();
  Element.prototype.scrollIntoView = scroll;
  window.history.replaceState(null, '', `/dashboard/fit-profile${hash}`);
  // The page is too short to scroll until the form has loaded.
  scroll.mockImplementation(() => expect(screen.queryByLabelText('referenceGarment')).toBeInTheDocument());
  await renderPage();
  expect(scroll).toHaveBeenCalledTimes(times);
  if (times) expect(scroll.mock.instances[0]).toBe(document.getElementById('fit-profile'));
});
