import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import OutfitsPage from '@/app/dashboard/outfits/page'
import { OutfitCard } from '@/components/outfits/outfit-card'
import { api } from '@/lib/api'
import type { Outfit } from '@/lib/hooks/use-outfits'

const nav = vi.hoisted(() => ({ params: new URLSearchParams(), replace: vi.fn() }))
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: nav.replace }),
  useSearchParams: () => nav.params,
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
  nav.replace.mockReset()
  nav.params = new URLSearchParams()
})

describe('outfit record list', () => {
  it('queries the default collection, preserving ready-to-wear when switching to Worn', async () => {
    vi.mocked(api.get).mockResolvedValue({ outfits: [savedRecord], total: 1, page: 1, has_more: false })
    const view = render(<OutfitsPage />, { wrapper })
    expect(await screen.findByText('Saved look')).toBeInTheDocument()
    expect(api.get).toHaveBeenCalledWith('/outfit-records', {
      params: { view: 'collection', page: '1', page_size: '24' },
    })
    expect(screen.queryByRole('button', { name: 'bulkActions.select' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'filters.readyToWear' }))
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/outfit-records', {
      params: expect.objectContaining({ view: 'collection', ready_to_wear: 'true' }),
    }))
    nav.params = new URLSearchParams('filter=worn')
    view.rerender(<OutfitsPage />)
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/outfit-records', {
      params: expect.objectContaining({ view: 'all', worn: 'true', ready_to_wear: 'true' }),
    }))
    nav.params = new URLSearchParams()
    view.rerender(<OutfitsPage />)
    expect(screen.queryByRole('button', { name: 'bulkActions.select' })).not.toBeInTheDocument()
    expect(api.post).not.toHaveBeenCalled()
  })

  it('clears bulk selection when switching from individual records to All', async () => {
    nav.params = new URLSearchParams('filter=ai')
    vi.mocked(api.get).mockResolvedValue({ outfits: [savedRecord], total: 1, page: 1, has_more: false })
    const view = render(<OutfitsPage />, { wrapper })
    fireEvent.click(await screen.findByRole('button', { name: 'bulkActions.select' }))
    expect(screen.getByRole('checkbox')).toBeInTheDocument()
    nav.params = new URLSearchParams()
    view.rerender(<OutfitsPage />)
    expect(await screen.findByText('Saved look')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('checkbox')).not.toBeInTheDocument())
    expect(screen.queryByRole('button', { name: 'bulkActions.select' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'bulkActions.delete' })).not.toBeInTheDocument()
    expect(api.post).not.toHaveBeenCalled()
  })

  it('keeps the default All view for an empty inventory', async () => {
    vi.mocked(api.get).mockResolvedValue({ outfits: [], total: 0, page: 1, has_more: false })
    render(<OutfitsPage />, { wrapper })
    expect(await screen.findByText('empty.all')).toBeInTheDocument()
    expect(nav.replace).not.toHaveBeenCalled()
    expect(api.get).toHaveBeenCalledWith('/outfit-records', {
      params: expect.objectContaining({ view: 'collection' }),
    })
  })

  it('reads the calendar month from the wears list, not from dated outfits', async () => {
    nav.params = new URLSearchParams('view=calendar&filter=worn')
    vi.mocked(api.get).mockResolvedValue({ outfits: [], total: 0, page: 1, has_more: false })
    render(<OutfitsPage />, { wrapper })
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/wears', expect.objectContaining({
      params: expect.objectContaining({ date_from: expect.any(String), date_to: expect.any(String) }),
    })))
    expect(vi.mocked(api.get).mock.calls.map(([path]) => path)).not.toContain('/outfits')
    expect(vi.mocked(api.get).mock.calls.map(([path]) => path)).not.toContain('/outfit-records')
  })

  it.each(['unknown', 'constructor'])('normalizes filter=%s to All and disables bulk actions', async (filter) => {
    nav.params = new URLSearchParams({ filter })
    vi.mocked(api.get).mockResolvedValue({ outfits: [savedRecord], total: 1, page: 1, has_more: false })
    render(<OutfitsPage />, { wrapper })
    expect(await screen.findByText('Saved look')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'filters.all' })).toHaveClass('border-primary')
    expect(screen.queryByRole('button', { name: 'bulkActions.select' })).not.toBeInTheDocument()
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
    const view = render(<OutfitsPage />, { wrapper })
    expect(await screen.findByText('Saved look')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'filters.toRate' }))
    expect(nav.replace).toHaveBeenCalledWith('/dashboard/outfits?filter=to-rate')
    nav.params = new URLSearchParams('filter=to-rate')
    view.rerender(<OutfitsPage />)
    expect(await screen.findByText('empty.toRate')).toBeInTheDocument()
    expect(api.get).toHaveBeenCalledWith('/outfit-records', {
      params: expect.objectContaining({ view: 'to-rate' }),
    })
    fireEvent.click(screen.getByRole('button', { name: 'filters.all' }))
    expect(nav.replace).toHaveBeenCalledWith('/dashboard/outfits')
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

it('lists a calendar day from its wears and its suggestions', async () => {
  nav.params = new URLSearchParams('view=calendar&month=2026-10')
  const look = (id: string, name: string) => ({ ...template, id, name, scheduled_for: null, group_size: 1, hidden_member_ids: [] })
  vi.mocked(api.get).mockImplementation(async (path) => {
    if (path === '/wears') return { wears: [{ wear_id: 'wear', local_date: '2026-10-15', outfit: look('worn', 'Worn look') }], total: 1, page: 1, has_more: false }
    if (path === '/suggestions') return [{ id: 'row', outfit_id: 'planned', suggested_for: '2026-10-15', occasion: 'casual', origin: 'scheduled', status: 'expired', proposed_items: [], outfit: look('planned', 'Planned look'), outfit_rating: null }]
    return { outfits: [], total: 0, page: 1, has_more: false }
  })
  render(<OutfitsPage />, { wrapper })
  fireEvent.click((await screen.findByText('15')).closest('button')!)
  expect(await screen.findByText('Planned look')).toBeInTheDocument()
  expect(screen.getByText('Worn look')).toBeInTheDocument()
  expect(api.get).toHaveBeenCalledWith('/suggestions', expect.objectContaining({ params: { date_from: '2026-10-01', date_to: '2026-10-31' } }))
})

const calendarLook = (id: string, name: string, items: { id: string; name: string; type: string }[] = []) => ({ ...template, id, name, items, scheduled_for: null, group_size: 1, hidden_member_ids: [] })
const piece = (id: string) => ({ id, name: id, type: 'shirt', image_url: `/photos/${id}.jpg`, thumbnail_url: `/photos/${id}.jpg`, medium_url: `/photos/${id}.jpg` })

function calendar(replies: { wears?: unknown; suggestions?: unknown; outfit?: unknown }) {
  nav.params = new URLSearchParams('view=calendar&month=2026-10')
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    const pick = async (reply: unknown) => { if (reply instanceof Error) throw reply; return reply }
    if (path === '/wears') return pick(replies.wears ?? { wears: [{ wear_id: 'wear', local_date: '2026-10-15', outfit: calendarLook('worn', 'Worn look') }], total: 1, page: 1, has_more: false })
    if (path === '/suggestions') {
      const rows = await pick(replies.suggestions ?? []) as ReturnType<typeof suggestedRow>[]
      if (!options?.params?.with_outfits) return rows
      // Each card holds only the pieces its own suggestion proposed.
      const look = await pick(replies.outfit ?? calendarLook('planned', 'Planned look')) as ReturnType<typeof calendarLook>
      return rows.map((row) => ({ ...row, outfit_rating: null, outfit: { ...look, items: look.items.filter((item) => row.proposed_items.some((entry) => entry.item_id === item.id)) } }))
    }
    return { outfits: [], total: 0, page: 1, has_more: false }
  })
  render(<OutfitsPage />, { wrapper })
}
const suggestedRow = (id: string, pieces: string[]) => ({ id, outfit_id: 'planned', suggested_for: '2026-10-15', occasion: 'casual', origin: 'scheduled', status: 'viewed', proposed_items: pieces.map((item_id, position) => ({ item_id, position, layer_type: null })) })

it('keeps the loaded wears when the suggestions request fails', async () => {
  calendar({ suggestions: new Error('down') })
  fireEvent.click((await screen.findByText('15')).closest('button')!)
  expect(await screen.findByText('Worn look')).toBeInTheDocument()
  expect(await screen.findByText('calendar.suggestedError')).toBeInTheDocument()
})

it('never counts zero outfits for a day whose suggested outfit cannot be read', async () => {
  calendar({ wears: { wears: [], total: 0, page: 1, has_more: false }, suggestions: [suggestedRow('row', [])], outfit: new Error('down') })
  fireEvent.click((await screen.findByText('15')).closest('button')!)
  expect(await screen.findByText('calendar.suggestedError')).toBeInTheDocument()
  expect(screen.queryByText(/calendar\.outfitCount|calendar\.noOutfitsOnDay/)).not.toBeInTheDocument()
})

it('gives each suggestion of a day its own card with the pieces it proposed', async () => {
  calendar({
    wears: { wears: [], total: 0, page: 1, has_more: false },
    suggestions: [suggestedRow('one', ['shirt', 'red-socks']), suggestedRow('two', ['shirt', 'blue-socks'])],
    outfit: calendarLook('planned', 'Planned look', [piece('shirt'), piece('red-socks'), piece('blue-socks')]),
  })
  fireEvent.click((await screen.findByText('15')).closest('button')!)
  await waitFor(() => expect(screen.getAllByText('Planned look')).toHaveLength(2))
  expect(screen.getAllByText('calendar.outfitCount')).toHaveLength(1)
  expect(screen.getAllByAltText('shirt')).toHaveLength(2)
  expect(screen.getAllByAltText('red-socks')).toHaveLength(1)
  expect(screen.getAllByAltText('blue-socks')).toHaveLength(1)
  // One request draws the whole chosen day.
  expect(vi.mocked(api.get).mock.calls.filter(([path]) => /^\/(outfits|items)\//.test(path))).toEqual([])
  expect(vi.mocked(api.get).mock.calls.filter(([, options]) => options?.params?.with_outfits)).toEqual([['/suggestions', expect.objectContaining({ params: { date_from: '2026-10-15', date_to: '2026-10-15', with_outfits: 'true' } })]])
})

it('shows the wears of a chosen day that belongs to the month before', async () => {
  nav.params = new URLSearchParams('view=calendar&month=2026-10')
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    if (path === '/wears') {
      const found = options?.params?.date_from === '2026-09-28' ? [{ wear_id: 'old', local_date: '2026-09-28', outfit: calendarLook('old', 'September look') }] : []
      return { wears: found, total: found.length, page: 1, has_more: false }
    }
    if (path === '/suggestions') return []
    return { outfits: [], total: 0, page: 1, has_more: false }
  })
  render(<OutfitsPage />, { wrapper })
  fireEvent.click((await screen.findAllByText('28'))[0].closest('button')!)
  expect(await screen.findByText('September look')).toBeInTheDocument()
})

it('keeps the month grid while a neighbouring month’s day loads', async () => {
  nav.params = new URLSearchParams('view=calendar&month=2026-10')
  const asked: string[] = []
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    if (path === '/wears') {
      if (options?.params?.date_from !== '2026-09-28') return { wears: [], total: 0, page: 1, has_more: false }
      asked.push(options.params.date_from)
      return new Promise(() => {})
    }
    if (path === '/suggestions') return []
    return { outfits: [], total: 0, page: 1, has_more: false }
  })
  render(<OutfitsPage />, { wrapper })
  fireEvent.click((await screen.findAllByText('28'))[0].closest('button')!)
  await waitFor(() => expect(asked).toEqual(['2026-09-28']))
  expect(screen.getByText('15').closest('button')).toBeInTheDocument()
})
