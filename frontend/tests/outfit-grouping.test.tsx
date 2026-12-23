import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import OutfitsPage from '@/app/dashboard/outfits/page'
import { OutfitCard } from '@/components/outfits/outfit-card'
import { api } from '@/lib/api'
import type { Outfit } from '@/lib/hooks/use-outfits'

const at = (query: string) => window.history.replaceState({}, '', `/dashboard/outfits${query && `?${query}`}`)
const goTo = (query: string) => act(() => {
  at(query)
  window.dispatchEvent(new PopStateEvent('popstate'))
})
const row = (name: string) => screen.getByRole('button', { name })
const selectOffered = async () => {
  fireEvent.keyDown(screen.getByRole('button', { name: 'list.menu' }), { key: 'Enter' })
  const offered = screen.queryByRole('menuitem', { name: 'bulkActions.select' })
  if (!offered) fireEvent.keyDown(screen.getByRole('menu'), { key: 'Escape' })
  return offered
}
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(window.location.search),
}))
vi.mock('@/lib/api', () => ({ api: { get: vi.fn(), post: vi.fn() }, setAccessToken: vi.fn() }))

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  client.setQueryData(['user-profile'], { timezone: 'UTC' })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

const template = {
  id: 'template', name: 'Saved look', occasion: 'casual', source: 'manual',
  status: 'pending', items: [], scheduled_for: null, created_at: '2026-10-20T00:00:00Z',
  group_size: 3, wear_count: 1, hidden_member_ids: ['original', 'wear'],
} as unknown as Outfit

const savedRecord = {
  id: 'template', name: 'Saved look', occasion: 'casual', source: 'manual',
  scheduled_for: null, pieces: [], wears: [], feedback: null,
}

afterEach(() => {
  vi.mocked(api.get).mockReset()
  vi.mocked(api.post).mockReset()
  at('')
})

describe('outfit record list', () => {
  it('queries the default collection, preserving ready-to-wear when switching to Worn', async () => {
    vi.mocked(api.get).mockResolvedValue({ outfits: [savedRecord], total: 1, page: 1, has_more: false })
    render(<OutfitsPage />, { wrapper })
    expect(await screen.findByText('Saved look')).toBeInTheDocument()
    expect(api.get).toHaveBeenCalledWith('/outfit-records', {
      params: { view: 'collection', page: '1', page_size: '30' },
    })
    expect(await selectOffered()).toBeNull()
    fireEvent.click(row('filters.readyToWear'))
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/outfit-records', {
      params: expect.objectContaining({ view: 'collection', ready_to_wear: 'true' }),
    }))
    goTo('filter=worn&ready=true')
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/outfit-records', {
      params: expect.objectContaining({ view: 'all', worn: 'true', ready_to_wear: 'true' }),
    }))
    goTo('')
    expect(await selectOffered()).toBeNull()
    expect(api.post).not.toHaveBeenCalled()
  })

  it('clears bulk selection when switching from individual records to All', async () => {
    at('filter=ai')
    vi.mocked(api.get).mockResolvedValue({ outfits: [savedRecord], total: 1, page: 1, has_more: false })
    render(<OutfitsPage />, { wrapper })
    await screen.findByText('Saved look')
    fireEvent.click((await selectOffered())!)
    expect(screen.getByRole('checkbox')).toBeInTheDocument()
    goTo('')
    expect(await screen.findByText('Saved look')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('checkbox')).not.toBeInTheDocument())
    expect(await selectOffered()).toBeNull()
    expect(screen.queryByRole('button', { name: 'bulkActions.delete' })).not.toBeInTheDocument()
    expect(api.post).not.toHaveBeenCalled()
  })

  it('keeps the default All view for an empty inventory', async () => {
    vi.mocked(api.get).mockResolvedValue({ outfits: [], total: 0, page: 1, has_more: false })
    render(<OutfitsPage />, { wrapper })
    expect(await screen.findByText('empty.all')).toBeInTheDocument()
    expect(api.get).toHaveBeenCalledWith('/outfit-records', {
      params: expect.objectContaining({ view: 'collection' }),
    })
  })

  it.each(['unknown', 'constructor'])('normalizes filter=%s to All and disables bulk actions', async (filter) => {
    at(`filter=${filter}`)
    vi.mocked(api.get).mockResolvedValue({ outfits: [savedRecord], total: 1, page: 1, has_more: false })
    render(<OutfitsPage />, { wrapper })
    expect(await screen.findByText('Saved look')).toBeInTheDocument()
    expect(row('filters.all')).toHaveAttribute('aria-pressed', 'true')
    expect(await selectOffered()).toBeNull()
    expect(api.get).toHaveBeenCalledWith('/outfit-records', {
      params: expect.objectContaining({ view: 'collection' }),
    })
    expect(api.post).not.toHaveBeenCalled()
  })

  it('opens To rate and returns to the default list using the filter buttons', async () => {
    vi.mocked(api.get).mockImplementation(async (path, options) => {
      const outfits = path === '/outfit-records' && options?.params?.view === 'collection'
        ? [savedRecord]
        : []
      return { outfits, total: outfits.length, page: 1, has_more: false }
    })
    render(<OutfitsPage />, { wrapper })
    expect(await screen.findByText('Saved look')).toBeInTheDocument()
    fireEvent.click(row('filters.toRate'))
    expect(window.location.search).toBe('?filter=to-rate')
    expect(await screen.findByText('empty.toRate')).toBeInTheDocument()
    expect(api.get).toHaveBeenCalledWith('/outfit-records', {
      params: expect.objectContaining({ view: 'to-rate' }),
    })
    fireEvent.click(row('filters.all'))
    expect(window.location.search).toBe('')
  })

  it('shows wear count and links to every hidden record without nested anchors', () => {
    const { container } = render(<OutfitCard outfit={template} />, { wrapper })
    expect(screen.getByText('wearCount')).toBeInTheDocument()
    fireEvent.click(screen.getByText('history'))
    expect(screen.getAllByRole('link').map((link) => link.getAttribute('href')).sort()).toEqual([
      '/dashboard/outfits/original', '/dashboard/outfits/template', '/dashboard/outfits/wear',
    ])
    expect(container.querySelector('a a')).toBeNull()
  })
})
