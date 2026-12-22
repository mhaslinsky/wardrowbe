import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { toast } from 'sonner'
import { afterEach, describe, expect, it, vi } from 'vitest'
import OutfitsPage from '@/app/dashboard/outfits/page'
import { api } from '@/lib/api'

const nav = vi.hoisted(() => ({ params: new URLSearchParams() }))

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn(), back: vi.fn() }),
  usePathname: () => '/dashboard/outfits',
  useSearchParams: () => nav.params,
}))
vi.mock('@/lib/api', () => ({
  api: { get: vi.fn(), post: vi.fn() },
  setAccessToken: vi.fn(),
}))
vi.mock('@/components/outfits/outfit-card', () => ({
  OutfitCard: ({ outfit }: { outfit: { id: string } }) => <div>{outfit.id}</div>,
}))

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  })
  client.setQueryData(['user-profile'], { timezone: 'UTC' })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

afterEach(() => {
  vi.mocked(api.get).mockReset()
  vi.mocked(api.post).mockReset()
  nav.params = new URLSearchParams()
})

describe('ready to wear', () => {
  it('requests clean outfits and restores the full list when reset', async () => {
    vi.mocked(api.get).mockImplementation(async (path, options) => {
      const params = (options as { params: Record<string, string> }).params
      const ids = path !== '/outfit-records' ? [] : params.ready_to_wear ? ['clean'] : ['clean', 'dirty']
      return { outfits: ids.map(id => ({ id, wears: [] })), total: ids.length, page: 1, page_size: 24, has_more: false }
    })
    render(<OutfitsPage />, { wrapper })
    expect(await screen.findByText('dirty')).toBeInTheDocument()
    fireEvent.click(screen.getByText('filters.readyToWear', { selector: 'button' }))
    await waitFor(() => expect(screen.queryByText('dirty')).not.toBeInTheDocument())
    expect(await screen.findByText('clean')).toBeInTheDocument()
    fireEvent.click(screen.getByText('filters.readyToWear', { selector: 'button' }))
    expect(await screen.findByText('dirty')).toBeInTheDocument()
  })

  it('says worn outfits were kept when a bulk delete refuses them', async () => {
    nav.params = new URLSearchParams('filter=ai')
    const refused = vi.spyOn(toast, 'error')
    vi.mocked(api.get).mockImplementation(async (path) => {
      const records = path === '/outfit-records' ? [{ id: 'worn', wears: [] }] : []
      return { outfits: records, total: records.length, page: 1, page_size: 24, has_more: false }
    })
    vi.mocked(api.post).mockResolvedValue({
      deleted: 0, failed: 1, errors: [], deleted_ids: [], refused_ids: ['worn'],
    })
    render(<OutfitsPage />, { wrapper })
    await screen.findByText('worn')
    fireEvent.click(await screen.findByText('bulkActions.select', { selector: 'button' }))
    fireEvent.click(screen.getByText('selectAll'))
    fireEvent.click(screen.getByLabelText('delete', { selector: 'button' }))
    fireEvent.click(screen.getByText('delete', { selector: 'button' }))
    await waitFor(() => expect(refused).toHaveBeenCalledWith('bulkActions.deleteRefused'))
    expect(refused).toHaveBeenCalledTimes(1)
  })

  it('deletes only the record IDs resolved with the active ready-to-wear filter', async () => {
    nav.params = new URLSearchParams('filter=ai')
    const matches = Array.from({ length: 25 }, (_, index) => ({
      id: index === 0 ? 'clean' : `clean-${index}`,
      wears: [],
    }))
    vi.mocked(api.get).mockImplementation(async (path, options) => {
      const params = (options as { params: Record<string, string> }).params
      if (path !== '/outfit-records') return { outfits: [], total: 0, page: 1, page_size: 1, has_more: false }
      const pageSize = Number(params.page_size)
      const records = params.ready_to_wear ? matches : [...matches, { id: 'dirty', wears: [] }]
      return { outfits: records.slice(0, pageSize), total: records.length, page: 1, page_size: pageSize, has_more: pageSize < records.length }
    })
    vi.mocked(api.post).mockResolvedValue({ deleted: 25, failed: 0, errors: [] })
    render(<OutfitsPage />, { wrapper })
    await screen.findByText('clean')
    fireEvent.click(screen.getByText('filters.readyToWear', { selector: 'button' }))
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/outfit-records', expect.objectContaining({
      params: expect.objectContaining({ ready_to_wear: 'true' }),
    })))
    await screen.findByText('clean')
    fireEvent.click(await screen.findByText('bulkActions.select', { selector: 'button' }))
    fireEvent.click(screen.getByText('selectAll'))
    fireEvent.click(screen.getByText('bulkActions.selectAllMatching', { selector: 'button' }))
    fireEvent.click(screen.getByLabelText('delete', { selector: 'button' }))
    fireEvent.click(screen.getByText('delete', { selector: 'button' }))
    expect(api.get).toHaveBeenCalledWith('/outfit-records', {
      params: expect.objectContaining({ source: 'scheduled,on_demand', ready_to_wear: 'true', page_size: '100' }),
    })
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/outfits/bulk/delete', {
      outfit_ids: matches.map(outfit => outfit.id),
    }))
  })
})
