import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import PairingsPage from '@/app/dashboard/pairings/page'
import { api } from '@/lib/api'

vi.mock('@/lib/api', () => ({
  api: { get: vi.fn(), delete: vi.fn() },
  setAccessToken: vi.fn(),
}))
vi.mock('@/lib/hooks/use-items', () => ({ useItemTypes: () => ({ data: [] }) }))
vi.mock('@/components/feedback-dialog', () => ({
  FeedbackDialog: ({ outfit }: { outfit: { id: string } }) => <div>rating {outfit.id}</div>,
}))
vi.mock('@/components/outfit-preview-dialog', () => ({
  OutfitPreviewDialog: ({ outfit }: { outfit: { id: string } }) => <div>preview {outfit.id}</div>,
}))

const matched = {
  id: 'pairing-1',
  outfit_id: 'outfit-1',
  occasion: 'pairing',
  status: 'accepted',
  source: 'pairing',
  source_item: null,
  items: [{ id: 'item-1', type: 'shirt', name: 'Shirt', position: 0 }],
  feedback: null,
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

async function renderPage() {
  vi.mocked(api.get).mockResolvedValue({
    pairings: [matched],
    total: 1,
    page: 1,
    page_size: 20,
    has_more: false,
  })
  render(<PairingsPage />, { wrapper })
  await screen.findByText('badge')
}

afterEach(() => {
  vi.mocked(api.get).mockReset()
  vi.mocked(api.delete).mockReset()
})

describe('a pairing matched to an existing outfit', () => {
  it('rates and previews the matched outfit', async () => {
    await renderPage()

    fireEvent.click(screen.getByRole('button', { name: /rateThisPairing/ }))
    expect(screen.getByText('rating outfit-1')).toBeInTheDocument()

    // The garment thumbnails are one unnamed button.
    fireEvent.click(document.querySelector('button.group')!)
    expect(screen.getByText('preview outfit-1')).toBeInTheDocument()
  })

  it('deletes by its own ID', async () => {
    vi.mocked(api.delete).mockResolvedValue(undefined)
    await renderPage()

    const [trash] = screen.getAllByRole('button')
      .filter((button) => button.querySelector('.lucide-trash-2, .lucide-trash2'))
    fireEvent.click(trash)

    await waitFor(() => expect(api.delete).toHaveBeenCalledWith('/pairings/pairing-1'))
  })
})
