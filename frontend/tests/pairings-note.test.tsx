import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { ReactNode } from 'react'
import { expect, it, vi } from 'vitest'
import PairingsPage from '@/app/dashboard/pairings/page'
import { api } from '@/lib/api'

vi.mock('@/lib/api', () => ({
  api: { get: vi.fn(), post: vi.fn() },
  setAccessToken: vi.fn(),
  getAccessToken: () => null,
  API_BASE_PATH: '/api/v1',
  ApiError: class extends Error {},
}))
vi.mock('@/lib/hooks/use-items', () => ({ useItemTypes: () => ({ data: [] }) }))

const worn = {
  id: 'pairing-1',
  outfit_id: 'outfit-1',
  occasion: 'pairing',
  status: 'accepted',
  source: 'pairing',
  source_item: null,
  items: [{ id: 'item-1', type: 'shirt', name: 'Shirt', position: 0 }],
  feedback: { rating: null, comment: 'Old note', worn_at: '2026-12-01' },
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

it('adds a note to a worn pairing without naming a wear, and never an empty one', async () => {
  vi.mocked(api.get).mockResolvedValue({
    pairings: [worn],
    total: 1,
    page: 1,
    page_size: 20,
    has_more: false,
  })
  vi.mocked(api.post).mockResolvedValue({})
  render(<PairingsPage />, { wrapper })

  fireEvent.click(await screen.findByRole('button', { name: 'addNote' }))
  const dialog = within(screen.getByRole('dialog'))
  const field = dialog.getByRole('textbox')
  const submit = dialog.getByRole('button', { name: 'submit' })
  expect(field).toHaveValue('')
  expect(submit).toBeDisabled()
  fireEvent.change(field, { target: { value: '   ' } })
  expect(submit).toBeDisabled()

  fireEvent.change(field, { target: { value: 'Runs warm' } })
  fireEvent.click(submit)

  await waitFor(() =>
    expect(api.post).toHaveBeenCalledWith('/outfits/outfit-1/feedback', { comment: 'Runs warm' }),
  )
})
