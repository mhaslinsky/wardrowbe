import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import PairingsPage from '@/app/dashboard/pairings/page'
import { api } from '@/lib/api'

vi.mock('@/lib/api', () => ({
  api: { get: vi.fn(), delete: vi.fn() },
  setAccessToken: vi.fn(),
  getAccessToken: () => null,
  API_BASE_PATH: '/api/v1',
  ApiError: class extends Error {},
}))
vi.mock('@/lib/hooks/use-items', () => ({ useItemTypes: () => ({ data: [] }) }))
// The stars' label carries the rating, so a test can read which stars show.
vi.mock('next-intl', () => ({
  useLocale: () => 'en',
  useTranslations: () =>
    Object.assign(
      (key: string, values?: { rating?: number }) =>
        values?.rating === undefined ? key : `${key} ${values.rating}`,
      { has: () => true },
    ),
}))
vi.mock('@/components/feedback-dialog', () => ({
  FeedbackDialog: ({ outfit }: { outfit: { id: string; feedback: unknown } }) => (
    <div>
      note {outfit.id} {outfit.feedback === null ? 'empty' : 'prefilled'}
    </div>
  ),
}))
vi.mock('@/components/outfit-preview-dialog', () => ({
  OutfitPreviewDialog: ({ outfit }: { outfit: { id: string } }) => <div>preview {outfit.id}</div>,
}))

const matched = {
  id: 'pairing-1',
  outfit_id: 'outfit-1',
  occasion: 'pairing',
  status: 'pending',
  source: 'pairing',
  source_item: null,
  items: [{ id: 'item-1', type: 'shirt', name: 'Shirt', position: 0 }],
  // Rated on the outfit: no feedback row, so no wear date either.
  feedback: { rating: 4, comment: null, worn_at: null },
}

function pageOf(feedback: typeof matched.feedback) {
  const pairing = { ...matched, feedback }
  return { pairings: [pairing], total: 1, page: 1, page_size: 20, has_more: false }
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

async function renderPage() {
  vi.mocked(api.get).mockResolvedValue(pageOf(matched.feedback))
  render(<PairingsPage />, { wrapper })
  await screen.findByText('badge')
}

afterEach(() => {
  vi.mocked(api.get).mockReset()
  vi.mocked(api.delete).mockReset()
  vi.mocked(global.fetch).mockReset()
})

describe('a pairing matched to an existing outfit', () => {
  it('rates and previews the matched outfit', async () => {
    await renderPage()

    fireEvent.click(screen.getByRole('button', { name: 'addNote' }))
    expect(screen.getByText('note outfit-1 empty')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'shirt' }))
    expect(screen.getByText('preview outfit-1')).toBeInTheDocument()
  })

  it('shows the stars of an outfit with no feedback row and changes them', async () => {
    await renderPage()
    expect(screen.getByRole('img', { name: 'ratedStars 4' })).toBeInTheDocument()
    vi.mocked(global.fetch).mockImplementation(async () => {
      // The refetch after rating returns what the server now holds.
      vi.mocked(api.get).mockResolvedValue(pageOf({ rating: 2, comment: null, worn_at: null }))
      return new Response('{}', { status: 200 })
    })

    fireEvent.click(screen.getByRole('button', { name: 'changeRating' }))
    const [, twoStars] = within(screen.getByRole('dialog')).getAllByRole('button', { name: 'rateStars' })
    fireEvent.click(twoStars)

    expect(await screen.findByRole('img', { name: 'ratedStars 2' })).toBeInTheDocument()
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/outfits/outfit-1/rating'),
      expect.objectContaining({ method: 'PUT', body: JSON.stringify({ rating: 2 }) }),
    )
  })

  it('deletes by its own ID', async () => {
    vi.mocked(api.delete).mockResolvedValue(undefined)
    await renderPage()

    fireEvent.click(screen.getByRole('button', { name: 'delete' }))

    await waitFor(() => expect(api.delete).toHaveBeenCalledWith('/pairings/pairing-1'))
  })
})
