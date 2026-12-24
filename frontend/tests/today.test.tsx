import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Today } from '@/components/look/today'
import { ApiError } from '@/lib/api'
import { queryKeys } from '@/lib/hooks/query-keys'
import { sessionMock } from './setup'

const state = vi.hoisted(() => ({
  suggestions: [] as unknown[],
  // What the strip reads: every row of the two days ahead.
  ahead: [] as unknown[],
  wears: [] as unknown[],
  preview: null as null | Record<string, string>,
  fail: [] as string[],
  // Keeps the next read of the wears waiting.
  hold: null as Promise<void> | null,
  // Keeps every read of the suggestions waiting until it resolves.
  slow: null as Promise<void> | null,
  items: [] as unknown[],
  get: vi.fn(),
  post: vi.fn(),
}))

vi.mock('@/lib/api', async (original) => {
  const actual = await original<typeof import('@/lib/api')>()
  return {
    ...actual,
    api: {
      get: async (path: string, options?: { params?: Record<string, string> }) => {
        state.get(path, options)
        if (path === '/suggestions') await state.slow
        if (path === '/wears' && state.hold) {
          const held = state.hold
          state.hold = null
          await held
          return { wears: [], has_more: false }
        }
        if (state.fail.includes(path)) throw new actual.ApiError('Down', 500, {})
        if (path === '/users/me') return { timezone: 'America/New_York' }
        if (path === '/users/me/preferences') return { temperature_unit: 'fahrenheit', default_occasion: 'casual' }
        if (path === '/weather/current') return { temperature: 2, temp_max: 17, condition: 'sunny' }
        if (path === '/suggestions') return options?.params?.date_from ? state.ahead : state.suggestions
        if (path === '/items') return { items: state.items, has_more: false, total: state.items.length, page: 1 }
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
// A wear logged through a suggestion names it.
const answeredWear = () => ({ ...wearOf('2026-12-22'), suggestion_id: 's-a' })

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return { client, ...render(<QueryClientProvider client={client}><Today /></QueryClientProvider>) }
}
const posted = () => state.post.mock.calls.map(([path]) => path)
const heading = (name: string) => screen.findByRole('heading', { name })

beforeEach(() => {
  // 10 PM on Dec 22 in New York, already Dec 23 in UTC.
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date('2026-12-23T03:00:00Z'))
  sessionMock.status = 'authenticated'
  state.suggestions = [suggestion('a', 'First'), suggestion('b', 'Second'), suggestion('c', 'Third')]
  state.ahead = []
  state.wears = []
  state.preview = null
  state.fail = []
  state.hold = null
  state.slow = null
  state.items = [{ id: 'spare', name: 'Spare shirt', type: 'shirt', status: 'ready', needs_wash: false, is_archived: false }]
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
  it('says that the first look was planned, and goes back to counting after it', async () => {
    const all = [{ ...suggestion('a', 'First'), origin: 'manual' }, suggestion('b', 'Second')]
    state.suggestions = all
    state.post.mockImplementationOnce(async () => { state.suggestions = all.slice(1); return {} })
    show()
    await heading('First')
    expect(screen.getByText('plannedOf')).toBeInTheDocument()
    expect(screen.queryByText('position')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'notToday' }))
    await heading('Second')
    expect(await screen.findByText('position')).toBeInTheDocument()
  })
  it('has nothing to count when the planned look is the only one', async () => {
    state.suggestions = [{ ...suggestion('a', 'Only'), origin: 'manual' }]
    show()
    await heading('Only')
    expect(screen.getByText('planned')).toBeInTheDocument()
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
    expect(within(screen.getByRole('region', { name: 'outfit' })).getByRole('button', { name: 'undo' })).toBeEnabled()
    expect(screen.getAllByRole('button', { name: 'undo' })).toHaveLength(1)
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    for (const name of ['wear', 'notToday', 'never', 'swap', 'swapOne']) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument()
    }
  })
  it('undoes the outfit on the picture from the picture', async () => {
    state.wears = [wearOf('2026-12-22')]
    state.post.mockImplementation(async () => { state.wears = []; return { learning_stale: false } })
    show()
    await heading('Worn look')
    fireEvent.click(within(screen.getByRole('region', { name: 'outfit' })).getByRole('button', { name: 'undo' }))
    expect(await heading('First')).toBeInTheDocument()
    expect(posted()).toEqual(['/wears/wear-2026-12-22/undo'])
  })
  it('shows the worn outfit and its Undo while the suggestions are still being read', async () => {
    state.wears = [wearOf('2026-12-22')]
    state.slow = new Promise(() => {})
    show()
    await heading('Worn look')
    expect(within(screen.getByRole('region', { name: 'outfit' })).getByRole('button', { name: 'undo' })).toBeEnabled()
  })
  it('asks about washed pieces from the picture, then puts the focus back on it', async () => {
    state.wears = [wearOf('2026-12-22')]
    state.post.mockRejectedValueOnce(new ApiError('washed', 409, { detail: { error_code: 'WASH_SINCE_WEAR', items: [{ id: 'x', name: 'Tee', washed_at: '2026-12-22' }] } }))
      .mockImplementation(async () => { state.wears = []; return { learning_stale: false } })
    show()
    await heading('Worn look')
    fireEvent.click(within(screen.getByRole('region', { name: 'outfit' })).getByRole('button', { name: 'undo' }))
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'confirm' }))
    await heading('First')
    expect(state.post).toHaveBeenLastCalledWith('/wears/wear-2026-12-22/undo', { washed_item_ids: ['x'] })
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('region', { name: 'outfit' })))
  })
  it('names the other outfits worn today, each with its own Undo', async () => {
    const other = wearOf('2026-12-22')
    state.wears = [wearOf('2026-12-22'), { ...other, wear_id: 'wear-other', outfit: { ...other.outfit, id: 'other', name: 'Other look' } }]
    state.post.mockResolvedValue({ learning_stale: false })
    show()
    await heading('Worn look')
    const row = screen.getByText('Other look').parentElement as HTMLElement
    fireEvent.click(within(row).getByRole('button', { name: 'undo' }))
    await waitFor(() => expect(posted()).toEqual(['/wears/wear-other/undo']))
    expect(within(screen.getByRole('region', { name: 'outfit' })).getByRole('button', { name: 'undo' })).toBeInTheDocument()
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
      if (path === '/suggestions/s-a/wear') state.wears = [answeredWear()]
      if (path === '/wears/wear-2026-12-22/undo') { state.wears = []; return { learning_stale: false } }
      return { outfit_id: 'worn', wear_id: 'wear-2026-12-22' }
    })
    fireEvent.click(screen.getByRole('button', { name: 'wear' }))
    const back = await screen.findByRole('button', { name: 'undo' })
    expect(back.closest('[data-action-bar]')).not.toBeNull()
    await waitFor(() => expect(back).toBeEnabled())
    fireEvent.click(back)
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
    expect(container.querySelectorAll('[data-date]')).toHaveLength(9)
    expect(state.get).toHaveBeenCalledWith('/wears', expect.objectContaining({ params: expect.objectContaining({ date_from: '2026-12-16', date_to: '2026-12-22' }) }))
  })
  it('leads from a day ahead to its plan, with the newest open plan as its picture', async () => {
    const row = (id: string, more: object = {}) => ({ ...suggestion(id, id), origin: 'manual', suggested_for: '2026-12-23', ...more })
    state.ahead = [row('older'), row('newest', { status: 'viewed' }), row('gone', { status: 'skipped' }), row('idea', { origin: 'scheduled' }), row('asked', { origin: 'on_demand', suggested_for: '2026-12-24' })]
    const { container } = show()
    await heading('First')
    const day = (date: string) => container.querySelector(`[data-date="${date}"]`) as HTMLElement
    await waitFor(() => expect(day('2026-12-23').querySelector('img')).toHaveAttribute('src', '/newest.webp'))
    expect(within(day('2026-12-23')).getByRole('link', { name: 'dayPlanned' })).toHaveAttribute('href', '/dashboard/plan?date=2026-12-23')
    expect(within(day('2026-12-24')).getByRole('link', { name: 'dayPlan' })).toHaveAttribute('href', '/dashboard/plan?date=2026-12-24')
    expect(day('2026-12-24').querySelector('img')).not.toBeInTheDocument()
    expect(day('2026-12-24').querySelector('.lucide-plus')).toBeInTheDocument()
    expect(state.get).toHaveBeenCalledWith('/suggestions', expect.objectContaining({ params: { date_from: '2026-12-23', date_to: '2026-12-24', with_outfits: 'true' } }))
  })
})

describe('a day without a picture of its own', () => {
  const PIECES = { tee: 't-shirt', jeans: 'jeans', boots: 'boots', coat: 'coat', cardigan: 'cardigan', socks: 'socks' }
  const holding = (id: string, names: (keyof typeof PIECES)[]) => ({
    ...outfit(id, id), items: names.map((name) => ({ id: name, name, type: PIECES[name], thumbnail_url: `/${name}.webp`, needs_wash: false })),
  })
  const drawn = (container: HTMLElement, date: string) =>
    Array.from(container.querySelectorAll(`[data-date="${date}"] img`), (image) => image.getAttribute('src'))

  it.each([
    [['tee'], ['tee']],
    [['jeans', 'tee'], ['tee', 'jeans']],
    [['socks', 'boots', 'tee', 'jeans'], ['tee', 'jeans', 'boots']],
    [['tee', 'cardigan', 'boots', 'jeans', 'coat', 'socks'], ['coat', 'cardigan', 'jeans', 'boots']],
    [['socks'], ['socks']],
  ] as const)('shows of %j whole %j, worn or planned', async (held, shown) => {
    state.wears = [{ ...wearOf('2026-12-18'), outfit: holding('old', [...held]) }]
    state.ahead = [{ ...suggestion('plan', 'plan'), origin: 'manual', suggested_for: '2026-12-23', outfit: holding('plan', [...held]) }]
    const { container } = show()
    await waitFor(() => expect(drawn(container, '2026-12-23')).toEqual(shown.map((name) => `/${name}.webp`)))
    expect(drawn(container, '2026-12-18')).toEqual(drawn(container, '2026-12-23'))
    container.querySelectorAll('[data-date="2026-12-23"] img').forEach((image) => expect(image).toHaveClass('object-contain'))
  })
  it('draws a planned day from its pieces, not from a photo of the outfit from another date', async () => {
    const planned = { ...holding('plan', ['tee', 'jeans']), card_image_url: '/another-day.webp' }
    state.ahead = [{ ...suggestion('plan', 'plan'), origin: 'manual', suggested_for: '2026-12-23', outfit: planned }]
    const { container } = show()
    await waitFor(() => expect(drawn(container, '2026-12-23')).toEqual(['/tee.webp', '/jeans.webp']))
  })
  it('keeps the outfit’s own picture, and the empty sign when no piece has one', async () => {
    const bare = holding('bare', ['tee'])
    state.wears = [
      { ...wearOf('2026-12-18'), outfit: { ...holding('own', ['tee', 'jeans']), card_image_url: '/me.webp' } },
      { ...wearOf('2026-12-19'), outfit: { ...bare, items: bare.items.map((item) => ({ ...item, thumbnail_url: null })) } },
    ]
    const { container } = show()
    await waitFor(() => expect(drawn(container, '2026-12-18')).toEqual(['/me.webp']))
    expect(container.querySelector('[data-date="2026-12-19"] .lucide-plus')).toBeInTheDocument()
  })
})

describe('an action applies to what the person saw', () => {
  const refetch = (client: QueryClient) => client.invalidateQueries()
  const ready = () => waitFor(() => expect(screen.getByRole('button', { name: 'wear' })).toBeEnabled())

  it('sends Never for the outfit the question was about, and names it', async () => {
    const { client } = show()
    await heading('First')
    fireEvent.click(screen.getByRole('button', { name: 'never' }))
    state.suggestions = state.suggestions.slice(1)
    await refetch(client)
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Second', hidden: true })).toBeInTheDocument())
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByText('First')).toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'never' }))
    await waitFor(() => expect(posted()).toEqual(['/suggestions/s-a/never']))
  })
  it('keeps the actions off until the answered outfit has gone, and keeps its Undo', async () => {
    state.post.mockResolvedValue({})
    const { client } = show()
    await heading('First')
    fireEvent.click(screen.getByRole('button', { name: 'notToday' }))
    fireEvent.click(screen.getByRole('button', { name: 'notToday' }))
    expect(await screen.findByRole('button', { name: 'undo' })).toBeInTheDocument()
    await waitFor(() => expect(state.get.mock.calls.filter(([path]) => path === '/suggestions').length).toBeGreaterThan(1))
    await new Promise((done) => queueMicrotask(() => done(null)))
    for (const name of ['notToday', 'wear', 'never', 'swap']) expect(screen.getByRole('button', { name })).toBeDisabled()
    expect(posted()).toEqual(['/suggestions/s-a/not-today'])
    state.suggestions = state.suggestions.slice(1)
    await refetch(client)
    await heading('Second')
    await ready()
    expect(screen.getByRole('button', { name: 'undo' })).toBeInTheDocument()
  })
  it('keeps an earlier Undo when a later Not today is refused', async () => {
    const all = state.suggestions
    state.post.mockImplementationOnce(async () => { state.suggestions = all.slice(1); return {} })
    show()
    await heading('First')
    fireEvent.click(screen.getByRole('button', { name: 'notToday' }))
    await heading('Second')
    await ready()
    state.post.mockRejectedValueOnce(new ApiError('closed', 409, {}))
    fireEvent.click(screen.getByRole('button', { name: 'notToday' }))
    expect(await screen.findByText('failed')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'undo' })).toBeInTheDocument()
  })
  it('drops an Undo that is refused and says so', async () => {
    const all = state.suggestions
    state.post.mockImplementationOnce(async () => { state.suggestions = all.slice(1); return {} })
    show()
    await heading('First')
    fireEvent.click(screen.getByRole('button', { name: 'notToday' }))
    await heading('Second')
    state.post.mockRejectedValueOnce(new ApiError('closed', 409, {}))
    fireEvent.click(await screen.findByRole('button', { name: 'undo' }))
    expect(await screen.findByText('undoGone')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'undo' })).not.toBeInTheDocument()
  })
  it('dates a wear when it is tapped, after midnight too', async () => {
    show()
    await heading('First')
    vi.setSystemTime(new Date('2026-12-23T06:00:00Z'))
    fireEvent.click(screen.getByRole('button', { name: 'wear' }))
    await waitFor(() => expect(state.post).toHaveBeenCalledWith('/outfits/a/wore', { date: '2026-12-23', item_ids: ['a-shirt'] }))
  })
  it('moves to the new day when the page is looked at again', async () => {
    show()
    await heading('First')
    vi.setSystemTime(new Date('2026-12-23T06:00:00Z'))
    fireEvent(document, new Event('visibilitychange'))
    await waitFor(() => expect(state.get).toHaveBeenCalledWith('/suggestions', expect.objectContaining({ params: expect.objectContaining({ date: '2026-12-23' }) })))
  })
})

describe('pictures and failures', () => {
  it('shows the person’s own photo of what is worn, with nothing to pay for', async () => {
    const entry = wearOf('2026-12-22')
    state.wears = [{ ...entry, outfit: { ...entry.outfit, card_image_url: '/photo.webp', card_image_choice: 'automatic' } }]
    show()
    const stage = await screen.findByRole('region', { name: 'outfit' })
    expect(stage.querySelector('[data-stage="current"] img')).toHaveAttribute('src', '/photo.webp')
    expect(within(stage).queryByRole('button', { name: 'see' })).not.toBeInTheDocument()
  })
  it('keeps what is on screen when a later read fails', async () => {
    const { client } = show()
    await heading('First')
    state.fail = ['/suggestions', '/wears']
    await act(async () => {
      await client.invalidateQueries()
      // react-query tells its observers on the next timer turn.
      await new Promise((done) => setTimeout(done, 0))
    })
    expect(client.getQueryCache().findAll().filter((query) => query.state.status === 'error')).toHaveLength(3)
    expect(screen.getByRole('heading', { name: 'First' })).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
  it.each([['/suggestions'], ['/wears']])('offers Try again when %s never arrived', async (path) => {
    state.fail = [path]
    show()
    const again = await screen.findByRole('button', { name: 'tryAgain' })
    state.fail = []
    fireEvent.click(again)
    expect(await heading('First')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument())
  })
  it('stops loading when the profile cannot be read', async () => {
    state.fail = ['/users/me']
    show()
    expect(await heading('First')).toBeInTheDocument()
  })
  it('gives two looks of one outfit their own keys', async () => {
    const errors = vi.spyOn(console, 'error')
    state.suggestions = [suggestion('a', 'First'), { ...suggestion('a', 'First'), id: 's-again' }]
    show()
    await heading('First')
    expect(errors.mock.calls.flat().join(' ')).not.toContain('same key')
    errors.mockRestore()
  })
})

describe('a swap and a list that cannot be read', () => {
  const swapShirt = async () => {
    fireEvent.click(screen.getByRole('button', { name: 'swap' }))
    const dialog = screen.getByRole('dialog')
    await within(dialog).findByRole('option', { name: 'Spare shirt' })
    fireEvent.change(within(dialog).getByRole('combobox'), { target: { value: 'spare' } })
    await waitFor(() => expect(within(dialog).getByRole('button', { name: 'wore' })).toBeEnabled())
    return () => fireEvent.click(within(dialog).getByRole('button', { name: 'wore' }))
  }

  it('keeps a swap on the outfit it was opened for', async () => {
    const { client } = show()
    await heading('First')
    const confirm = await swapShirt()
    state.suggestions = state.suggestions.slice(1)
    await client.invalidateQueries({ queryKey: ['day-suggestions'] })
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Second', hidden: true })).toBeInTheDocument())
    confirm()
    await waitFor(() => expect(state.post).toHaveBeenCalledWith('/suggestions/s-a/wear', { item_ids: ['spare'] }))
  })
  it('dates a swap opened before midnight when it is confirmed', async () => {
    show()
    await heading('First')
    const confirm = await swapShirt()
    vi.setSystemTime(new Date('2026-12-23T06:00:00Z'))
    fireEvent(document, new Event('visibilitychange'))
    await waitFor(() => expect(state.get).toHaveBeenCalledWith('/suggestions', expect.objectContaining({ params: expect.objectContaining({ date: '2026-12-23' }) })))
    confirm()
    await waitFor(() => expect(state.post).toHaveBeenCalledWith('/outfits/a/wore', { date: '2026-12-23', item_ids: ['spare'] }))
  })
  it.each([['wear'], ['swap']])('offers Try again and then Undo when only the wears cannot be read after %s', async (name) => {
    show()
    await heading('First')
    const confirm = name === 'swap' ? await swapShirt() : () => fireEvent.click(screen.getByRole('button', { name: 'wear' }))
    state.post.mockImplementation(async () => {
      state.fail = ['/wears']
      state.suggestions = state.suggestions.slice(1)
      return { outfit_id: 'a' }
    })
    confirm()
    const again = await screen.findByRole('button', { name: 'tryAgain' })
    expect(screen.getByRole('alert')).toHaveTextContent('notRefreshed')
    expect(screen.getByRole('button', { name: 'wear' })).toBeDisabled()
    state.fail = []
    state.wears = [answeredWear()]
    fireEvent.click(again)
    expect(await screen.findByRole('button', { name: 'undo' })).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument())
  })
  it.each([['never'], ['notToday'], ['wear']])('offers Try again when the list cannot be read after %s', async (name) => {
    state.post.mockImplementation(async () => { state.fail = ['/suggestions', '/wears']; return { outfit_id: 'a' } })
    show()
    await heading('First')
    fireEvent.click(screen.getByRole('button', { name }))
    if (name === 'never') fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name }))
    const again = await screen.findByRole('button', { name: 'tryAgain' })
    expect(screen.getByRole('button', { name: 'wear' })).toBeDisabled()
    state.fail = []
    state.suggestions = state.suggestions.slice(1)
    fireEvent.click(again)
    expect(await heading('Second')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('button', { name: 'wear' })).toBeEnabled())
  })
})

describe('flick', () => {
  const picture = () => screen.getByRole('region', { name: 'outfit' })
  const drag = (distance: number, end: 'pointerUp' | 'pointerCancel' = 'pointerUp') => {
    const at = (clientX: number) => ({ pointerId: 1, isPrimary: true, button: 0, clientX })
    fireEvent.pointerDown(picture(), at(200))
    fireEvent.pointerMove(picture(), at(200 + distance))
    fireEvent[end](picture(), at(200 + distance))
  }
  const ready = () => waitFor(() => expect(screen.getByRole('button', { name: 'notToday' })).toBeEnabled())
  // Answers each post the way the server's lists would change.
  function serve() {
    const all = state.suggestions as ReturnType<typeof suggestion>[]
    let open = [...all]
    state.post.mockImplementation(async (path: string) => {
      const [, , id, action, undo] = path.split('/')
      if (path.startsWith('/wears/')) {
        state.wears = []
        state.suggestions = open
        return { learning_stale: false }
      }
      if (undo) open = all.filter((row) => row.id === id || open.includes(row))
      else if (action === 'not-today') open = open.filter((row) => row.id !== id)
      else state.wears = [{ ...wearOf('2026-12-22'), suggestion_id: id }]
      state.suggestions = open
      return { outfit_id: 'worn', wear_id: action === 'wear' ? 'wear-2026-12-22' : null }
    })
  }

  it.each([[-111, '/suggestions/s-a/not-today'], [111, '/suggestions/s-a/wear']])('answers a drag of %s px', async (distance, path) => {
    serve()
    show()
    await heading('First')
    drag(distance)
    expect(await screen.findByRole('button', { name: 'undo' })).toBeInTheDocument()
    expect(posted()).toEqual([path])
  })
  it('springs back from a short drag and from one the browser takes for scrolling', async () => {
    show()
    await heading('First')
    drag(-110)
    drag(300, 'pointerCancel')
    expect(state.post).not.toHaveBeenCalled()
    expect(picture().querySelector<HTMLElement>('[data-stage="current"]')!.style.transform).toBe('')
  })
  it('steps Undo back one at a time across both kinds', async () => {
    serve()
    show()
    await heading('First')
    drag(-150)
    await heading('Second')
    await ready()
    drag(150)
    await screen.findByRole('button', { name: 'wearing' })
    await waitFor(() => expect(screen.getByRole('button', { name: 'undo' })).toBeEnabled())
    fireEvent.click(screen.getByRole('button', { name: 'undo' }))
    await heading('Second')
    await ready()
    fireEvent.click(screen.getByRole('button', { name: 'undo' }))
    await heading('First')
    await waitFor(() => expect(screen.queryByRole('button', { name: 'undo' })).not.toBeInTheDocument())
    expect(posted()).toEqual(['/suggestions/s-a/not-today', '/suggestions/s-b/wear', '/wears/wear-2026-12-22/undo', '/suggestions/s-a/not-today/undo'])
  })
  it('keeps Undo after the last outfit', async () => {
    state.suggestions = [suggestion('a', 'Only')]
    serve()
    show()
    await heading('Only')
    drag(-150)
    await heading('nothing')
    fireEvent.click(await screen.findByRole('button', { name: 'undo' }))
    expect(await heading('Only')).toBeInTheDocument()
    expect(picture().querySelector<HTMLElement>('[data-stage="current"]')!.style.transform).toBe('')
  })
  it.each([[-150], [150]])('puts the outfit back when a drag of %s px cannot be saved', async (distance) => {
    state.post.mockRejectedValue(new Error('offline'))
    show()
    await heading('First')
    drag(distance)
    expect(await screen.findByText('failed')).toBeInTheDocument()
    expect(picture().querySelector<HTMLElement>('[data-stage="current"]')!.style.transform).toBe('')
    expect(screen.queryByRole('button', { name: 'undo' })).not.toBeInTheDocument()
  })
  it.each([['saved'], ['refused']])('holds a flick at the next outfit until the first is %s', async (outcome) => {
    serve()
    const save = state.post.getMockImplementation()!
    let release = () => {}
    state.post.mockImplementationOnce((path: string) => new Promise((done, fail) => {
      release = () => (outcome === 'saved' ? done(save(path)) : fail(new Error('offline')))
    }))
    show()
    await heading('First')
    drag(-150)
    drag(-150)
    await waitFor(() => expect(posted()).toHaveLength(1))
    expect(posted()).toEqual(['/suggestions/s-a/not-today'])
    await act(async () => release())
    if (outcome === 'saved') {
      await heading('Third')
      expect(posted()).toEqual(['/suggestions/s-a/not-today', '/suggestions/s-b/not-today'])
    } else {
      expect(await screen.findByText('failed')).toBeInTheDocument()
      await ready()
      expect(posted()).toEqual(['/suggestions/s-a/not-today'])
      expect(screen.getByRole('heading', { name: 'First' })).toBeInTheDocument()
    }
  })
  // Lets anything a gesture started reach the server stub before nothing is asserted.
  const settle = () => act(async () => { await new Promise((done) => setTimeout(done, 0)) })

  it.each([['ArrowLeft', 'ArrowRight', '/suggestions/s-a/not-today'], ['ArrowRight', 'ArrowLeft', '/suggestions/s-a/wear']])('answers %s on the focused picture only', async (key, other, path) => {
    serve()
    show()
    await heading('First')
    fireEvent.keyDown(screen.getByRole('link', { name: 'First' }), { key: other })
    await settle()
    fireEvent.keyDown(picture(), { key })
    await waitFor(() => expect(posted()).toEqual([path]))
  })
  it.each([['altKey'], ['ctrlKey'], ['metaKey'], ['shiftKey'], ['repeat']])('leaves an arrow with %s alone', async (modifier) => {
    serve()
    show()
    await heading('First')
    fireEvent.keyDown(picture(), { key: 'ArrowLeft', [modifier]: true })
    await settle()
    expect(state.post).not.toHaveBeenCalled()
  })

  const held = () => {
    serve()
    const save = state.post.getMockImplementation()!
    const gate = { release: (_saved: boolean) => {} }
    state.post.mockImplementationOnce((path: string) => new Promise((done, fail) => {
      gate.release = (saved) => (saved ? done(save(path)) : fail(new Error('offline')))
    }))
    return gate
  }
  const at = (clientX: number) => ({ pointerId: 1, isPrimary: true, button: 0, clientX })

  it('drops a drag begun on the next outfit when the first comes back', async () => {
    const gate = held()
    show()
    await heading('First')
    drag(-150)
    await waitFor(() => expect(posted()).toHaveLength(1))
    fireEvent.pointerDown(picture(), at(200))
    fireEvent.pointerMove(picture(), at(40))
    await act(async () => gate.release(false))
    expect(await screen.findByText('failed')).toBeInTheDocument()
    expect(picture().querySelector<HTMLElement>('[data-stage="current"]')!.style.transform).toBe('')
    fireEvent.pointerUp(picture(), at(40))
    await settle()
    expect(posted()).toHaveLength(1)
  })
  it('drops a drag when a read changes the outfit in front', async () => {
    const { client } = show()
    await heading('First')
    fireEvent.pointerDown(picture(), at(200))
    fireEvent.pointerMove(picture(), at(40))
    state.suggestions = state.suggestions.slice(1)
    await act(async () => { await client.invalidateQueries() })
    await heading('Second')
    fireEvent.pointerUp(picture(), at(40))
    await settle()
    expect(state.post).not.toHaveBeenCalled()
  })
  it('does not answer a button pressed on another outfit', async () => {
    const { client } = show()
    await heading('First')
    const button = screen.getByRole('button', { name: 'notToday' })
    const finger = { pointerType: 'touch', pointerId: 1, isPrimary: true, button: 0, clientX: 0, clientY: 0 }
    fireEvent.pointerDown(button, finger)
    state.suggestions = state.suggestions.slice(1)
    await act(async () => { await client.invalidateQueries() })
    await heading('Second')
    fireEvent.pointerUp(button, finger)
    fireEvent.click(button, { detail: 1 })
    await settle()
    expect(state.post).not.toHaveBeenCalled()
  })

  const wornByDrag = async () => {
    drag(150)
    await screen.findByRole('button', { name: 'wearing' })
    await waitFor(() => expect(screen.getByRole('button', { name: 'undo' })).toBeEnabled())
  }
  const undo = () => fireEvent.click(screen.getByRole('button', { name: 'undo' }))

  it('takes back the wear its save answered, not another of the same outfit', async () => {
    serve()
    show()
    await heading('First')
    const save = state.post.getMockImplementation()!
    state.post.mockImplementationOnce(async (path: string) => {
      const answer = await save(path)
      state.wears = [{ ...answeredWear(), wear_id: 'wear-elsewhere' }]
      return answer
    })
    drag(150)
    const bar = (await screen.findByRole('button', { name: 'wearing' })).closest('[data-action-bar]') as HTMLElement
    await waitFor(() => expect(within(bar).getByRole('button', { name: 'undo' })).toBeEnabled())
    fireEvent.click(within(bar).getByRole('button', { name: 'undo' }))
    await waitFor(() => expect(posted()).toContain('/wears/wear-2026-12-22/undo'))
  })
  it('keeps the Undo of a wear while the wears cannot be read', async () => {
    serve()
    const { client } = show()
    await heading('First')
    await wornByDrag()
    state.fail = ['/wears']
    await act(async () => { await client.invalidateQueries() })
    const again = await screen.findByRole('button', { name: 'tryAgain' })
    expect(screen.getByRole('button', { name: 'undo' })).toBeDisabled()
    state.fail = []
    fireEvent.click(again)
    await waitFor(() => expect(screen.getByRole('button', { name: 'undo' })).toBeEnabled())
  })
  it('asks about washed pieces from the bar, after midnight too, and keeps the Undo until it is done', async () => {
    serve()
    show()
    await heading('First')
    await wornByDrag()
    vi.setSystemTime(new Date('2026-12-23T06:00:00Z'))
    fireEvent(document, new Event('visibilitychange'))
    await waitFor(() => expect(state.get).toHaveBeenCalledWith('/suggestions', expect.objectContaining({ params: expect.objectContaining({ date: '2026-12-23' }) })))
    state.post.mockRejectedValueOnce(new ApiError('washed', 409, { detail: { error_code: 'WASH_SINCE_WEAR', items: [{ id: 'x', name: 'Tee', washed_at: '2026-12-22' }] } }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'undo' })).toBeEnabled())
    undo()
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'confirm' }))
    await waitFor(() => expect(state.post).toHaveBeenLastCalledWith('/wears/wear-2026-12-22/undo', { washed_item_ids: ['x'] }))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'undo' })).not.toBeInTheDocument())
  })
  it.each([[500, 1], [409, 1], [404, 0]])('after a %s the Undo of a wear is left %s times', async (status, left) => {
    serve()
    show()
    await heading('First')
    await wornByDrag()
    state.post.mockRejectedValueOnce(new ApiError('no', status, {}))
    undo()
    await screen.findByText(left ? 'failed' : 'undoGone')
    expect(screen.queryAllByRole('button', { name: 'undo' }).filter((button) => button.closest('[data-action-bar]'))).toHaveLength(left)
  })
  it('stops asking for a new read once both lists have been read after an answer', async () => {
    state.post.mockImplementation(async () => { state.fail = ['/wears']; state.suggestions = state.suggestions.slice(1); return { outfit_id: 'a' } })
    const { client } = show()
    await heading('First')
    fireEvent.click(screen.getByRole('button', { name: 'notToday' }))
    await screen.findByRole('button', { name: 'tryAgain' })
    state.fail = []
    await act(async () => { await client.invalidateQueries() })
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument())
    state.fail = ['/wears']
    await act(async () => { await client.invalidateQueries(); await new Promise((done) => setTimeout(done, 0)) })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
  it('does not count a read that began before the answer', async () => {
    state.fail = ['/wears']
    state.post.mockImplementation(async () => { state.suggestions = state.suggestions.slice(1); return {} })
    show()
    const again = await screen.findByRole('button', { name: 'tryAgain' })
    state.fail = []
    let release = () => {}
    state.hold = new Promise((done) => { release = done })
    fireEvent.click(again)
    state.fail = ['/wears']
    fireEvent.click(screen.getByRole('button', { name: 'notToday' }))
    await heading('Second')
    await act(async () => { release(); await new Promise((done) => setTimeout(done, 0)) })
    expect(await screen.findByRole('button', { name: 'tryAgain' })).toBeInTheDocument()
  })
  it('says where an outfit brought back under a worn one is', async () => {
    serve()
    const { client } = show()
    await heading('First')
    drag(-150)
    await heading('Second')
    await ready()
    state.wears = [wearOf('2026-12-22')]
    await act(async () => { await client.invalidateQueries() })
    await heading('Worn look')
    fireEvent.click(within(document.querySelector('[data-action-bar]') as HTMLElement).getByRole('button', { name: 'undo' }))
    expect(await screen.findByText('backUnderWorn')).toBeInTheDocument()
  })
  it('sets the picture to leave a pinch to the browser (the setting only, no zoom is driven)', async () => {
    show()
    await heading('First')
    expect(picture()).toHaveClass('touch-pan-y', 'touch-pinch-zoom')
  })
  const onPicture = () => waitFor(() => expect(document.activeElement).toBe(picture()))
  it('does not count the new day’s first read when it began before a swap was saved', async () => {
    show()
    await heading('First')
    fireEvent.click(screen.getByRole('button', { name: 'swap' }))
    const dialog = screen.getByRole('dialog')
    await within(dialog).findByRole('option', { name: 'Spare shirt' })
    fireEvent.change(within(dialog).getByRole('combobox'), { target: { value: 'spare' } })
    await waitFor(() => expect(within(dialog).getByRole('button', { name: 'wore' })).toBeEnabled())
    let saved = () => {}
    state.post.mockImplementationOnce(() => new Promise((done) => { saved = () => done({ outfit_id: 'a' }) }))
    let release = () => {}
    state.hold = new Promise((done) => { release = done })
    vi.setSystemTime(new Date('2026-12-23T06:00:00Z'))
    fireEvent.click(within(dialog).getByRole('button', { name: 'wore' }))
    await waitFor(() => expect(state.hold).toBeNull())
    state.fail = ['/wears']
    await act(async () => { saved(); await new Promise((done) => setTimeout(done, 0)) })
    await act(async () => { release(); await new Promise((done) => setTimeout(done, 0)) })
    expect(await screen.findByRole('button', { name: 'tryAgain' })).toBeInTheDocument()
  })
  it.each([['never'], ['swap']])('puts the focus on the picture after a %s confirmed in its question', async (name) => {
    serve()
    state.post.mockImplementation(async () => { state.suggestions = state.suggestions.slice(1); return { outfit_id: 'a' } })
    show()
    await heading('First')
    screen.getByRole('button', { name }).focus()
    fireEvent.click(screen.getByRole('button', { name }))
    const dialog = screen.getByRole('dialog')
    if (name === 'swap') {
      await within(dialog).findByRole('option', { name: 'Spare shirt' })
      fireEvent.change(within(dialog).getByRole('combobox'), { target: { value: 'spare' } })
      await waitFor(() => expect(within(dialog).getByRole('button', { name: 'wore' })).toBeEnabled())
    }
    fireEvent.click(within(dialog).getByRole('button', { name: name === 'swap' ? 'wore' : name }))
    await heading('Second')
    await onPicture()
  })
  it('puts the focus on the picture after the washed question is confirmed', async () => {
    serve()
    show()
    await heading('First')
    await wornByDrag()
    state.post.mockRejectedValueOnce(new ApiError('washed', 409, { detail: { error_code: 'WASH_SINCE_WEAR', items: [{ id: 'x', name: 'Tee', washed_at: '2026-12-22' }] } }))
    screen.getByRole('button', { name: 'undo' }).focus()
    undo()
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'confirm' }))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'undo' })).not.toBeInTheDocument())
    await onPicture()
  })
  it('puts the focus on the picture once the only outfit is brought back', async () => {
    state.suggestions = [suggestion('a', 'Only')]
    serve()
    show()
    await heading('Only')
    drag(-150)
    await heading('nothing')
    const back = await screen.findByRole('button', { name: 'undo' })
    back.focus()
    let release = () => {}
    state.slow = new Promise((done) => { release = done })
    fireEvent.click(back)
    await waitFor(() => expect(screen.queryByRole('button', { name: 'undo' })).not.toBeInTheDocument())
    await act(async () => { await new Promise((done) => setTimeout(done, 0)) })
    await act(async () => release())
    await heading('Only')
    await onPicture()
  })
  it('keeps Undo beside Try again when there is no outfit and the list cannot be read', async () => {
    state.suggestions = [suggestion('a', 'Only')]
    serve()
    show()
    await heading('Only')
    drag(-150)
    await heading('nothing')
    state.fail = ['/suggestions']
    vi.setSystemTime(new Date('2026-12-23T06:00:00Z'))
    fireEvent(document, new Event('visibilitychange'))
    expect(await screen.findByRole('button', { name: 'tryAgain' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'undo' })).toBeInTheDocument()
  })
  it('drops a Not today that is not found, so that the one before it can be undone', async () => {
    serve()
    show()
    await heading('First')
    drag(-150)
    await heading('Second')
    await ready()
    drag(-150)
    await heading('Third')
    await ready()
    state.post.mockRejectedValueOnce(new ApiError('missing', 404, {}))
    undo()
    expect(await screen.findByText('undoGone')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('button', { name: 'undo' })).toBeEnabled())
    undo()
    await waitFor(() => expect(posted().at(-1)).toBe('/suggestions/s-a/not-today/undo'))
  })
  it('reads again a list on screen whose first read an answer cancelled', async () => {
    serve()
    let reads = 0
    // The first read never ends by itself.
    function Month() {
      const { data } = useQuery({ queryKey: queryKeys.wears.range('2026-11-01', '2026-11-30'), queryFn: () => (++reads === 1 ? new Promise<string>(() => {}) : Promise.resolve('November read')) })
      return <p>{data}</p>
    }
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    render(<QueryClientProvider client={client}><Today /><Month /></QueryClientProvider>)
    await heading('First')
    drag(-150)
    expect(await screen.findByText('November read')).toBeInTheDocument()
  })
  it('leaves the focus alone when the picture was scrolled away, so an arrow answers nothing', async () => {
    const gate = held()
    show()
    await heading('First')
    // Nothing has the focus, so the answer may place it.
    fireEvent.click(screen.getByRole('button', { name: 'notToday' }))
    await waitFor(() => expect(state.post).toHaveBeenCalled())
    vi.spyOn(picture(), 'getBoundingClientRect').mockReturnValue({ top: -900, bottom: -200 } as DOMRect)
    await act(async () => gate.release(true))
    await heading('Second')
    await ready()
    await settle()
    fireEvent.keyDown(document.activeElement!, { key: 'ArrowLeft' })
    await settle()
    expect(posted()).toEqual(['/suggestions/s-a/not-today'])
  })
  it('puts the focus on Generate when the answer leaves no picture and no bar', async () => {
    state.suggestions = [suggestion('a', 'Only')]
    state.post.mockImplementation(async () => { state.suggestions = []; return {} })
    show()
    await heading('Only')
    screen.getByRole('button', { name: 'never' }).focus()
    fireEvent.click(screen.getByRole('button', { name: 'never' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'never' }))
    await heading('nothing')
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('button', { name: 'generate' })))
  })
  it('does not move the focus on a later read after an Undo above has failed', async () => {
    state.wears = [wearOf('2026-12-22')]
    show()
    await heading('Worn look')
    state.post.mockRejectedValueOnce(new ApiError('Down', 500, {}))
    undo()
    await screen.findByText('failed')
    ;(document.activeElement as HTMLElement).blur()
    const reads = state.get.mock.calls.length
    vi.setSystemTime(new Date('2026-12-23T06:00:00Z'))
    fireEvent(document, new Event('visibilitychange'))
    await waitFor(() => expect(state.get.mock.calls.length).toBeGreaterThan(reads))
    await heading('First')
    await settle()
    expect(document.activeElement).toBe(document.body)
  })
  it.each([['First', 2], ['Only', 1]])('keeps the focus in reach after an arrow answers %s', async (name, count) => {
    if (count === 1) state.suggestions = [suggestion('a', 'Only')]
    serve()
    show()
    await heading(name)
    picture().focus()
    fireEvent.keyDown(picture(), { key: count === 1 ? 'ArrowLeft' : 'ArrowRight' })
    await waitFor(() => expect(screen.getByRole('button', { name: 'undo' })).toBeEnabled())
    await waitFor(() => expect(document.activeElement).toBe(count === 1 ? screen.getByRole('button', { name: 'undo' }) : picture()))
  })
})
