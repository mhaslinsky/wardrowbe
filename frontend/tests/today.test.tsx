import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Today } from '@/components/look/today'
import { sessionMock } from './setup'

const state = vi.hoisted(() => ({
  suggestions: [] as unknown[],
  wears: [] as unknown[],
  preview: null as null | Record<string, string>,
  get: vi.fn(),
  post: vi.fn(),
}))

vi.mock('@/lib/api', async (original) => {
  const actual = await original<typeof import('@/lib/api')>()
  return {
    ...actual,
    api: {
      get: async (path: string, options?: unknown) => {
        state.get(path, options)
        if (path === '/users/me') return { timezone: 'America/New_York' }
        if (path === '/users/me/preferences') return { temperature_unit: 'fahrenheit', default_occasion: 'casual' }
        if (path === '/weather/current') return { temperature: 2, temp_max: 17, condition: 'sunny' }
        if (path === '/suggestions') return state.suggestions
        if (path === '/wears') return { wears: state.wears, has_more: false }
        if (path.endsWith('/preview')) {
          if (state.preview) return state.preview
          throw new actual.ApiError('No preview', 404, { detail: 'NO_PREVIEW' })
        }
        throw new actual.ApiError('Unknown', 404, {})
      },
      post: (...args: unknown[]) => state.post(...args),
    },
  }
})
vi.mock('@/components/outfits/outfit-card-rating', () => ({ OutfitCardRating: () => <button type="button">rate</button> }))

const outfit = (id: string, name: string) => ({
  id,
  name,
  occasion: 'casual',
  items: [{ id: `${id}-shirt`, name: `${name} shirt`, type: 'shirt', thumbnail_url: `/${id}.webp`, needs_wash: false }],
})
const suggestion = (id: string, name: string) => ({ id: `s-${id}`, status: 'suggested', origin: 'on_demand', outfit: outfit(id, name), outfit_rating: null })
const wearOf = (date: string, name = 'Worn look') => ({ wear_id: `wear-${date}`, local_date: date, outfit: outfit('worn', name) })

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(<QueryClientProvider client={client}><Today /></QueryClientProvider>)
}
const posted = () => state.post.mock.calls.map(([path]) => path)
const heading = (name: string) => screen.findByRole('heading', { name })

beforeEach(() => {
  // 10 PM on Dec 22 in New York, already Dec 23 in UTC.
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date('2026-12-23T03:00:00Z'))
  sessionMock.status = 'authenticated'
  state.suggestions = [suggestion('a', 'First'), suggestion('b', 'Second'), suggestion('c', 'Third')]
  state.wears = []
  state.preview = null
  state.get.mockReset()
  state.post.mockReset().mockResolvedValue({ outfit_id: 'a' })
})
afterEach(() => {
  vi.useRealTimers()
  sessionMock.status = 'unauthenticated'
})

describe('day states', () => {
  it('shows the first of several suggestions with the weather and its pieces', async () => {
    show()
    expect(await heading('First')).toBeInTheDocument()
    expect(screen.getByText('position')).toBeInTheDocument()
    expect(await screen.findByText('36°')).toBeInTheDocument()
    expect(screen.getByText('63°')).toBeInTheDocument()
    expect(screen.getByText('First shirt')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Second' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'anotherIdea' })).toHaveAttribute('href', '/dashboard/suggest')
  })
  it('shows a single suggestion', async () => {
    state.suggestions = [suggestion('a', 'Only')]
    show()
    expect(await heading('Only')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'notToday' })).toBeEnabled()
  })
  it('offers outfits when there is no open suggestion, and asks only on a tap', async () => {
    state.suggestions = []
    show()
    expect(await heading('nothing')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'wear' })).not.toBeInTheDocument()
    expect(state.post).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'generate' }))
    await waitFor(() => expect(state.post).toHaveBeenCalledWith('/outfits/suggest-options', { date: '2026-12-22', occasion: 'casual' }))
  })
  it('shows what is already worn, without the suggestion actions', async () => {
    state.wears = [wearOf('2026-12-22')]
    show()
    expect(await heading('Worn look')).toBeInTheDocument()
    expect(screen.getByText('wearing')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'undo' })).toBeInTheDocument()
    for (const name of ['wear', 'notToday', 'never', 'swap', 'swapOne']) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument()
    }
  })
  it('shows the pieces without a picture and draws only on a tap', async () => {
    show()
    expect(await screen.findByRole('button', { name: 'see' })).toBeEnabled()
    await waitFor(() => expect(state.get.mock.calls.some(([path]) => path === '/outfits/b/preview')).toBe(true))
    expect(screen.getByRole('img', { name: 'First shirt' })).toBeInTheDocument()
    expect(state.post).not.toHaveBeenCalled()
    state.post.mockReturnValue(new Promise(() => {}))
    fireEvent.click(screen.getByRole('button', { name: 'see' }))
    expect(await screen.findByRole('status')).toHaveTextContent('drawing')
    expect(posted()).toEqual(['/outfits/a/preview'])
  })
  it('shows the preview picture when there is one', async () => {
    state.preview = { image_url: '/full.webp', medium_url: '/medium.webp' }
    show()
    const stage = await screen.findByRole('region', { name: 'outfit' })
    await waitFor(() => expect(stage.querySelector('[data-stage="current"] img')).toHaveAttribute('src', '/medium.webp'))
    expect(within(stage).queryByRole('button', { name: 'see' })).not.toBeInTheDocument()
    expect(state.post).not.toHaveBeenCalled()
  })
})

describe('actions', () => {
  it('logs the wear through the suggestion and undoes it', async () => {
    show()
    await heading('First')
    state.post.mockImplementation(async (path: string) => {
      if (path === '/suggestions/s-a/wear') state.wears = [wearOf('2026-12-22')]
      if (path === '/wears/wear-2026-12-22/undo') { state.wears = []; return { learning_stale: false } }
      return { outfit_id: 'a' }
    })
    fireEvent.click(screen.getByRole('button', { name: 'wear' }))
    fireEvent.click(await screen.findByRole('button', { name: 'undo' }))
    expect(await heading('First')).toBeInTheDocument()
    expect(posted()).toEqual(['/suggestions/s-a/wear', '/wears/wear-2026-12-22/undo'])
    expect(screen.getByRole('status')).toHaveTextContent('undone')
  })
  it('moves on after Not today and brings the outfit back on Undo', async () => {
    show()
    await heading('First')
    const all = state.suggestions
    state.post.mockImplementation(async (path: string) => {
      state.suggestions = path.endsWith('/undo') ? all : all.slice(1)
      return {}
    })
    fireEvent.click(screen.getByRole('button', { name: 'notToday' }))
    expect(await heading('Second')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'undo' }))
    expect(await heading('First')).toBeInTheDocument()
    expect(posted()).toEqual(['/suggestions/s-a/not-today', '/suggestions/s-a/not-today/undo'])
  })
  it.each([['wear'], ['notToday']])('keeps the outfit and says so when %s fails', async (name) => {
    state.post.mockRejectedValue(new Error('offline'))
    show()
    await heading('First')
    fireEvent.click(screen.getByRole('button', { name }))
    expect(await screen.findByText('failed')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'First' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'undo' })).not.toBeInTheDocument()
  })
  it('asks once before Never', async () => {
    show()
    await heading('First')
    fireEvent.click(screen.getByRole('button', { name: 'never' }))
    expect(state.post).not.toHaveBeenCalled()
    const dialog = screen.getByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'never' }))
    await waitFor(() => expect(posted()).toEqual(['/suggestions/s-a/never']))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })
})

describe('week strip', () => {
  it('puts a late evening wear on the person’s day and links the empty past days to logging', async () => {
    state.wears = [wearOf('2026-12-22'), wearOf('2026-12-18', 'Older')]
    const { container } = show()
    await heading('Worn look')
    const day = (date: string) => container.querySelector(`[data-date="${date}"]`) as HTMLElement
    expect(day('2026-12-22')).toHaveAttribute('aria-current', 'date')
    expect(within(day('2026-12-22')).getByRole('link')).toHaveAttribute('href', '/dashboard/outfits/worn')
    expect(day('2026-12-18').querySelector('img')).toHaveAttribute('src', '/worn.webp')
    expect(within(day('2026-12-21')).getByRole('link')).toHaveAttribute('href', '/dashboard/suggest?date=2026-12-21')
    expect(within(day('2026-12-24')).queryByRole('link')).not.toBeInTheDocument()
    expect(container.querySelectorAll('[data-date]')).toHaveLength(9)
    expect(state.get).toHaveBeenCalledWith('/wears', expect.objectContaining({ params: expect.objectContaining({ date_from: '2026-12-16', date_to: '2026-12-22' }) }))
  })
})
