import { useSyncExternalStore } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import SuggestPage from '@/app/dashboard/suggest/page'
import { api, ApiError, NetworkError } from '@/lib/api'
import { createQueryClient } from '@/lib/query-client'

type Row = { id: string; name: string; outfitId?: string; date: string; origin?: string; items?: object[]; rating?: number; unowned?: string[]; proposed?: object[] }

const TODAY = '2026-10-24'
const TOMORROW = '2026-10-25'
const state = vi.hoisted(() => ({
  profileReady: true,
  perDay: undefined as number | undefined,
  rows: [] as Row[],
  wears: [] as { wear_id: string; local_date: string; outfit: object }[],
  records: [] as { id: string; name: string; never_at?: string; ready?: boolean }[],
  fail: [] as string[],
  pickerFilter: undefined as string | undefined,
  push: vi.fn(),
  toast: vi.fn(),
}))
vi.mock('sonner', () => ({ toast: { error: state.toast } }))
vi.mock('next/navigation', () => {
  const listen = (hear: () => void) => {
    window.addEventListener('popstate', hear)
    return () => window.removeEventListener('popstate', hear)
  }
  return {
    useRouter: () => ({ push: state.push }),
    useSearchParams: () => new URLSearchParams(useSyncExternalStore(listen, () => window.location.search)),
  }
})
vi.mock('@/lib/api', async (original) => ({
  ...await original<typeof import('@/lib/api')>(),
  api: { get: vi.fn(), post: vi.fn() },
}))
vi.mock('@/lib/hooks/use-user', () => ({
  useUserToday: () => () => '2026-10-24',
  useUserProfile: () => ({ data: state.profileReady ? { timezone: 'America/New_York' } : undefined }),
}))
vi.mock('@/lib/hooks/use-preferences', () => ({ usePreferences: () => ({ data: { default_occasion: 'casual', options_per_day: state.perDay } }) }))
vi.mock('@/components/shared/item-picker', () => ({
  ItemPicker: ({ filterType, onToggle }: { filterType?: string; onToggle: (item: object) => void }) => {
    state.pickerFilter = filterType
    return <button type="button" onClick={() => onToggle({ id: 'boots', name: 'Boots', type: 'boots' })}>take boots</button>
  },
}))
vi.mock('next/image', () => ({ default: () => null }))

const shirt = { id: 'shirt', type: 'shirt', name: 'Shirt' }
const outfit = (id: string, name: string, items: object[] = [shirt]) => ({ id, name, occasion: 'casual', status: 'pending', items, feedback: null })
const wearOf = (id: string, date: string, items?: object[]) => ({ wear_id: `wear-${id}`, local_date: date, outfit: outfit(id, id, items) })
let queryClient: QueryClient
const wrapper = ({ children }: { children: React.ReactNode }) => <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>

const show = (query = '') => {
  window.history.replaceState({}, '', `/dashboard/suggest${query}`)
  return render(<SuggestPage />, { wrapper })
}
const button = (name: string) => screen.getByRole('button', { name })
const section = (name: string) => screen.findByRole('region', { name })
const tile = async (name: string) => (await screen.findByRole('link', { name })).closest('li') as HTMLElement
const press = async (name: string, action: string) => {
  const control = within(await tile(name)).getByRole('button', { name: action })
  await act(async () => { fireEvent.click(control) })
}
const sheet = () => within(screen.getByRole('dialog'))
const posts = (pattern: RegExp) => vi.mocked(api.post).mock.calls.filter(([path]) => pattern.test(path))
const click = async (name: string) => {
  await waitFor(() => expect(button(name)).toBeEnabled())
  await act(async () => { fireEvent.click(button(name)) })
}

beforeEach(() => {
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  vi.clearAllMocks()
  Object.assign(state, { profileReady: true, perDay: undefined, wears: [], records: [], fail: [], rows: [{ id: 'first', name: 'Look', date: TODAY }, { id: 'ahead', name: 'Later', date: TOMORROW }] })
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    const params = (options as { params?: Record<string, string> } | undefined)?.params ?? {}
    if (state.fail.includes(path)) throw new ApiError('Down', 400, {})
    if (path === '/suggestions') {
      const rows = state.rows.filter((row) => row.date === (params.date ?? params.date_from))
      const idOf = (row: Row) => row.outfitId ?? `outfit-${row.id}`
      const plans = rows.filter((row) => row.origin === 'manual')
      // The day alone hides an option that is also a plan; the range has every row.
      const listed = params.date ? [...plans, ...rows.filter((row) => row.origin !== 'manual' && !plans.some((plan) => idOf(plan) === idOf(row)))] : rows
      return listed.map(({ id, name, date, outfitId = `outfit-${id}`, origin = 'on_demand', items, rating = null, unowned = [], proposed = [] }) => ({
        id, outfit_id: outfitId, status: 'suggested', origin, occasion: 'casual', suggested_for: date, proposed_items: proposed, outfit: { ...outfit(outfitId, name, items), unowned_item_ids: unowned }, outfit_rating: rating,
      }))
    }
    if (path === '/wears') {
      const wears = state.wears.filter((wear) => params.before ? wear.local_date < params.before : wear.local_date === params.date_from)
      return { wears, total: wears.length, page: 1, has_more: false }
    }
    if (path === '/outfit-records') {
      const page = Number(params.page), size = Number(params.page_size)
      const found = state.records.filter((record) => (!params.is_lookbook || record.ready) && record.name.includes(params.search ?? ''))
      return {
        outfits: found.slice((page - 1) * size, page * size).map(({ id, name, never_at = null }) => ({ ...outfit(id, name), pieces: [shirt], rating: null, wears: [], unowned_item_ids: [], never_at })),
        total: found.length, page, has_more: page * size < found.length,
      }
    }
    if (path === '/outfits/other') return outfit('other', 'Other look')
    if (path === '/items/types') return [{ type: 'flats', count: 1 }, { type: 'shirt', count: 2 }, { type: 'underwear', count: 3 }]
    if (path === '/items/linked') return { id: 'linked', name: 'Linked coat', type: 'coat' }
    if (path === '/weather/current') return { temperature: 10, feels_like: 8, precipitation_chance: 20, wind_speed: 9, condition: 'cloudy' }
    return { outfits: [], items: [], total: 0, has_more: false }
  })
  vi.mocked(api.post).mockImplementation(async (path, body) => {
    const id = path.split('/')[2]
    if (path === '/outfits/suggest-options') {
      state.rows.push({ id: `new-${state.rows.length}`, name: 'Fresh', date: (body as { date: string }).date })
      return []
    }
    if (path.endsWith('/wear') || path.endsWith('/wore')) {
      state.rows = []
      state.wears = [wearOf('worn', (body as { date?: string } | undefined)?.date ?? TODAY)]
      return path.endsWith('/wear') ? { outfit_id: `outfit-${id}` } : { id }
    }
    state.rows = state.rows.filter((row) => row.id !== id)
    return {}
  })
})
afterEach(() => {
  cleanup()
  queryClient.clear()
  window.history.replaceState({}, '', '/')
})

it('asks for the day on screen, and plans a day ahead instead of logging it', async () => {
  show()
  await tile('Look')
  await click('next')
  await tile('Later')
  await click('generate')
  expect(api.post).toHaveBeenCalledWith('/outfits/suggest-options', expect.objectContaining({ date: TOMORROW }))
  expect(within(await tile('Later')).queryByRole('button', { name: 'wore' })).not.toBeInTheDocument()
  await press('Later', 'planNamed')
  expect(posts(/plan$/)).toEqual([['/suggestions/plan', { outfit_id: 'outfit-ahead', date: TOMORROW, suggestion_id: 'ahead' }]])
  expect(posts(/\/wear$|\/wore$/)).toEqual([])
  await click('previous')
  await press('Look', 'wore')
  expect(api.post).toHaveBeenCalledWith('/suggestions/first/wear', undefined)
  expect(await section('worn')).toBeVisible()
})

it.each([
  ['', 'today', ''], [`?date=${TOMORROW}`, 'tomorrow', `?date=${TOMORROW}`], ['?date=2026-10-20', 'Tue, Oct 20', '?date=2026-10-20'],
  ['?date=2026-11-20', 'today', '?date=2026-11-20'], ['?date=2026-02-30', 'today', '?date=2026-02-30'],
])('opens "%s" on %s', async (query, title, kept) => {
  show(query)
  expect(await screen.findByRole('heading', { level: 1, name: title })).toBeVisible()
  expect(window.location.search).toBe(kept)
})

it('steps between days, never past tomorrow, keeps the day in the address and goes back to today', async () => {
  show()
  await click('next')
  expect(window.location.search).toBe(`?date=${TOMORROW}`)
  expect(button('next')).toBeDisabled()
  await click('showToday')
  expect(window.location.search).toBe('')
  await click('previous')
  expect(screen.getByRole('heading', { level: 1, name: 'Fri, Oct 23' })).toBeVisible()
  expect(screen.queryByRole('button', { name: 'generate' })).not.toBeInTheDocument()
  expect(screen.queryByRole('region', { name: 'options' })).not.toBeInTheDocument()
})

it('logs one of your outfits on a past day', async () => {
  state.records = [{ id: 'saved', name: 'Saved look', never_at: '2026-01-01' }]
  show('?date=2026-10-20')
  await press('Saved look', 'wore')
  expect(posts(/wore$/)).toEqual([['/outfits/saved/wore', { date: '2026-10-20' }]])
  expect(await section('worn')).toBeVisible()
  expect(screen.getByRole('status')).toHaveTextContent('logged')
})

it('takes the piece from the link, the occasion and the weather into the request', async () => {
  show('?item=linked')
  expect(await screen.findByText('Linked coat')).toBeVisible()
  expect(screen.getByText(/10°C/)).toBeVisible()
  await click('office')
  await click('rain')
  fireEvent.change(screen.getByRole('slider'), { target: { value: '7' } })
  await click('generate')
  expect(api.post).toHaveBeenCalledWith('/outfits/suggest-options', {
    date: TODAY, occasion: 'office', include_items: ['linked'],
    weather_override: { temperature: 7, feels_like: 7, humidity: 50, precipitation_chance: 80, condition: 'rainy' },
  })
  await click('weatherOverride.forecast')
  await click('baseItem.remove')
  await click('generate')
  expect(api.post).toHaveBeenLastCalledWith('/outfits/suggest-options', { date: TODAY, occasion: 'office', include_items: [] })
})

it('builds around a piece picked here', async () => {
  show()
  await click('baseItem.chooseItem')
  await act(async () => { fireEvent.click(sheet().getByRole('button', { name: 'take boots' })) })
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(screen.getByText('Boots')).toBeVisible()
  await click('generate')
  expect(api.post).toHaveBeenCalledWith('/outfits/suggest-options', expect.objectContaining({ include_items: ['boots'] }))
})

it('offers each bottom type and every owned type as a filter, but no underwear', async () => {
  show()
  await click('baseItem.chooseItem')
  for (const type of ['pants', 'jeans', 'chinos', 'trousers', 'joggers', 'sweatpants']) expect(sheet().getByRole('button', { name: type })).toBeVisible()
  const flats = await sheet().findByRole('button', { name: 'flats' })
  expect(sheet().getAllByRole('button', { name: 'shirt' })).toHaveLength(1)
  expect(sheet().queryByRole('button', { name: 'underwear' })).toBeNull()
  expect(sheet().queryByRole('button', { name: 'heels' })).toBeNull()
  await act(async () => { fireEvent.click(flats) })
  expect(state.pickerFilter).toBe('flats')
})

it('offers only new suggestions once the day has all its options, and passes over the open ones first', async () => {
  state.rows = ['one', 'two', 'three'].map((id) => ({ id, name: id, date: TODAY }))
  show()
  await tile('one')
  expect(screen.queryByRole('button', { name: 'generate' })).not.toBeInTheDocument()
  await click('options.generateNew')
  expect(vi.mocked(api.post).mock.calls.map(([path]) => path)).toEqual(['/suggestions/one/skip', '/suggestions/two/skip', '/suggestions/three/skip', '/outfits/suggest-options'])
  expect(await tile('Fresh')).toBeVisible()
  expect(screen.queryByText('one')).not.toBeInTheDocument()
})

it('goes on when a suggestion it passes over was worn elsewhere, and never skips an outfit', async () => {
  const post = vi.mocked(api.post).getMockImplementation()!
  vi.mocked(api.post).mockImplementation(async (path, body) => {
    if (path.endsWith('/skip')) throw new ApiError('Answered', 409, {})
    return post(path, body)
  })
  show()
  await tile('Look')
  await click('options.generateNew')
  expect(posts(/suggest-options/)).toHaveLength(1)
  expect(posts(/^\/outfits\/.*\/skip$/)).toEqual([])
})

it('sends one request for two quick taps', async () => {
  show()
  await waitFor(() => expect(button('generate')).toBeEnabled())
  await act(async () => { fireEvent.click(button('generate')); fireEvent.click(button('generate')) })
  expect(posts(/suggest-options/)).toHaveLength(1)
})

it('keeps the note dialog open with an error when the dismissal is refused', async () => {
  show()
  await press('Look', 'more')
  fireEvent.click(sheet().getByRole('button', { name: 'notToday' }))
  vi.mocked(api.post).mockRejectedValueOnce(new Error('Suggestion is already answered'))
  await act(async () => { fireEvent.click(sheet().getByRole('button', { name: 'notToday' })) })
  expect(sheet().getByRole('alert')).toHaveTextContent('failed')
})

it('offers what a suggestion allows, and no Accept', async () => {
  show()
  await press('Look', 'more')
  for (const name of ['swap', 'rate', 'save', 'notToday', 'never']) expect(sheet().getByRole('button', { name })).toBeEnabled()
  expect(screen.queryByRole('button', { hidden: true, name: /accept|loveIt|chooseThis/i })).not.toBeInTheDocument()
})

it('says when wearing it fails, and allows another try', async () => {
  show()
  await tile('Look')
  vi.mocked(api.post).mockRejectedValueOnce(new Error('offline'))
  await press('Look', 'wore')
  expect(screen.getByRole('status')).toHaveTextContent('failed')
  await press('Look', 'wore')
  expect(screen.getByRole('status')).toHaveTextContent('logged')
})

it('names the outfit already logged for the day', async () => {
  show()
  await tile('Look')
  vi.mocked(api.post).mockRejectedValueOnce(new ApiError('Logged', 409, { detail: { error_code: 'DAY_LOGGED', existing_ids: ['other'] } }))
  await press('Look', 'wore')
  await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('alreadyLogged'))
})

it('does not name a wear on a day the person has moved on to', async () => {
  let finish!: (answer: unknown) => void
  show()
  await tile('Look')
  vi.mocked(api.post).mockReturnValueOnce(new Promise((resolve) => { finish = resolve }))
  await press('Look', 'wore')
  fireEvent.click(button('next'))
  await act(async () => finish({ outfit_id: 'outfit-first' }))
  expect(screen.getByRole('status')).toHaveTextContent('')
})

it('cannot log an outfit without pieces', async () => {
  state.rows = [{ id: 'bare', name: 'Bare', date: TODAY, items: [] }]
  show()
  expect(within(await tile('Bare')).getByRole('button', { name: 'wore' })).toBeDisabled()
  await press('Bare', 'more')
  expect(sheet().getByRole('button', { name: 'swap' })).toBeDisabled()
})

it('waits for the person’s profile before anything can be asked for or logged', async () => {
  state.profileReady = false
  state.records = [{ id: 'saved', name: 'Saved look' }]
  show()
  for (const name of ['previous', 'next', 'generate']) expect(button(name)).toBeDisabled()
  expect(within(await tile('Saved look')).getByRole('button', { name: 'wore' })).toBeDisabled()
  fireEvent.click(button('generate'))
  expect(api.post).not.toHaveBeenCalled()
})

it('shows only what is worn on a logged day, with Undo and Replace', async () => {
  state.wears = [wearOf('Worn look', TODAY)]
  state.rows = []
  state.records = [{ id: 'saved', name: 'Saved look' }]
  show()
  const worn = within(await section('worn'))
  expect(worn.getByRole('link', { name: 'Worn look' })).toBeVisible()
  expect(worn.getByRole('button', { name: 'undo' })).toBeEnabled()
  expect(worn.getByRole('button', { name: 'replace' })).toBeEnabled()
  for (const name of ['generate', 'options.generateNew', 'wore']) expect(screen.queryByRole('button', { name })).not.toBeInTheDocument()
  expect(screen.queryByText('Saved look')).not.toBeInTheDocument()
})

it('offers Replace only when one undo frees the day, and does not log a suggestion over it', async () => {
  state.wears = [wearOf('Morning', TODAY), wearOf('Evening', TODAY)]
  show()
  expect(within(await section('worn')).getAllByRole('button', { name: 'undo' })).toHaveLength(2)
  expect(screen.queryByRole('button', { name: 'replace' })).not.toBeInTheDocument()
  expect(within(await tile('Look')).getByRole('button', { name: 'wore' })).toBeDisabled()
})

it('replaces with any saved outfit, not only the first page of them', async () => {
  state.wears = [wearOf('Worn look', TODAY)]
  state.rows = []
  const get = vi.mocked(api.get).getMockImplementation()!
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    if (path === '/outfits') {
      const page = Number(options!.params!.page)
      expect(options!.params).toMatchObject({ is_lookbook: 'true', owned_only: 'true' })
      return { outfits: [outfit(`saved-${page}`, `Saved ${page}`)], total: 2, page, has_more: page < 2 }
    }
    if (path === '/items') return { items: [{ ...shirt, status: 'ready', is_archived: false }], total: 1, page: 1, has_more: false }
    return get(path, options)
  })
  show()
  await section('worn')
  await click('replace')
  expect(await sheet().findByRole('button', { name: 'Saved 2' })).toBeVisible()
})

it('shows failed reads with a way to try again, and asks for nothing meanwhile', async () => {
  state.fail = ['/wears', '/suggestions', '/outfit-records']
  show()
  expect(await screen.findByText('calendar.wornError')).toBeVisible()
  expect(await screen.findByText('calendar.suggestedError')).toBeVisible()
  expect(await screen.findByText('loadError')).toBeVisible()
  expect(button('generate')).toBeDisabled()
  state.fail = []
  await act(async () => { screen.getAllByRole('button', { name: 'tryAgain' }).forEach((again) => fireEvent.click(again)) })
  expect(await tile('Look')).toBeVisible()
})

it('lists a few of your outfits, more when asked, and searches all of them', async () => {
  state.records = Array.from({ length: 40 }, (_, index) => ({ id: `r${index}`, name: `Outfit ${index}` }))
  show()
  const yours = await section('yours')
  await within(yours).findByRole('link', { name: 'Outfit 0' })
  expect(within(yours).getAllByRole('listitem')).toHaveLength(6)
  await click('showMore')
  expect(within(yours).getAllByRole('listitem')).toHaveLength(12)
  fireEvent.change(within(yours).getByRole('searchbox'), { target: { value: 'Outfit 39' } })
  expect(await within(yours).findByRole('link', { name: 'Outfit 39' })).toBeVisible()
  expect(within(yours).getAllByRole('listitem')).toHaveLength(1)
})

it('lists a few past wears with their days, and more when asked', async () => {
  state.wears = Array.from({ length: 9 }, (_, index) => wearOf(`Past ${index}`, `2026-10-${String(23 - index).padStart(2, '0')}`))
  show()
  await click('past')
  const past = await section('past')
  expect(await within(past).findByText('Fri, Oct 23')).toBeVisible()
  expect(within(past).getAllByRole('listitem')).toHaveLength(6)
  await click('showMore')
  expect(within(past).getAllByRole('listitem')).toHaveLength(9)
  expect(screen.queryByRole('button', { name: 'showMore' })).not.toBeInTheDocument()
})

const plannedDay = () => {
  state.rows = [
    { id: 'plan', name: 'Two', outfitId: 'two', date: TOMORROW, origin: 'manual' },
    ...['one', 'two', 'three'].map((id) => ({ id: `s-${id}`, name: id, outfitId: id, date: TOMORROW })),
  ]
}

it('counts the option behind a plan, so a full day offers only New suggestions, with the weather', async () => {
  plannedDay()
  show(`?date=${TOMORROW}`)
  await tile('Two')
  await waitFor(() => expect(button('options.generateNew')).toBeEnabled())
  await click('rain')
  expect(screen.queryByRole('button', { name: 'generate' })).not.toBeInTheDocument()
  await click('options.generateNew')
  expect(posts(/skip$/).map(([path]) => path).sort()).toEqual(['/suggestions/s-one/skip', '/suggestions/s-three/skip', '/suggestions/s-two/skip'])
  expect(api.post).toHaveBeenLastCalledWith('/outfits/suggest-options', expect.objectContaining({ date: TOMORROW, weather_override: expect.objectContaining({ condition: 'rainy' }) }))
  expect(within(await tile('Two')).getByRole('button', { name: 'plannedNamed' })).toBeVisible()
})

it('offers Get options where a poorly rated option leaves room', async () => {
  state.rows = ['one', 'two', 'three'].map((id) => ({ id, name: id, date: TODAY }))
  const get = vi.mocked(api.get).getMockImplementation()!
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    const answer = await get(path, options)
    return path === '/suggestions' ? (answer as { id: string }[]).map((row) => ({ ...row, outfit_rating: row.id === 'one' ? 2 : null })) : answer
  })
  show()
  await tile('one')
  expect(button('generate')).toBeEnabled()
})

it('marks the planned outfit in Your outfits and does not plan it again', async () => {
  plannedDay()
  state.records = [{ id: 'two', name: 'Two saved' }, { id: 'other', name: 'Other saved' }]
  show(`?date=${TOMORROW}`)
  await tile('Two')
  await press('Two saved', 'plannedNamed')
  expect(api.post).not.toHaveBeenCalled()
  expect(within(await tile('Other saved')).getByRole('button', { name: 'planNamed' })).toBeEnabled()
})

it('leaves an earlier plan from Build out of a day ahead', async () => {
  state.rows = [{ id: 'new', name: 'Newest', date: TOMORROW, origin: 'manual' }, { id: 'old', name: 'Earlier', date: TOMORROW, origin: 'manual' }]
  show(`?date=${TOMORROW}`)
  await tile('Newest')
  expect(screen.queryByRole('link', { name: 'Earlier' })).not.toBeInTheDocument()
})

it('keeps two suggestions of one outfit apart', async () => {
  state.rows = ['grey', 'blue'].map((id) => ({ id, name: `${id} socks`, outfitId: 'same', date: TODAY }))
  show()
  await tile('grey socks')
  await press('blue socks', 'wore')
  expect(posts(/wear$/)).toEqual([['/suggestions/blue/wear', undefined]])
})

it.each([
  ['unavailable', 403, 'OUTFIT_ITEM_OWNERSHIP'], ['never', 409, 'OUTFIT_MARKED_NEVER'], ['detail.alreadyLogged', 409, 'DAY_LOGGED'], ['failed', 500, undefined],
])('says "%s" when a plan is refused, and stays usable', async (line, status, code) => {
  show(`?date=${TOMORROW}`)
  await tile('Later')
  vi.mocked(api.post).mockRejectedValueOnce(new ApiError('Refused', status, { detail: { error_code: code } }))
  await press('Later', 'planNamed')
  expect(screen.getByRole('status')).toHaveTextContent(line)
  await press('Later', 'planNamed')
  expect(screen.getByRole('status')).toHaveTextContent('plannedNamed')
})

it.each([[503, 0], [400, 1]])('after a %s shows the server’s own words %s times', async (status, times) => {
  queryClient = createQueryClient()
  show()
  await tile('Look')
  vi.mocked(api.post).mockRejectedValueOnce(new ApiError('Server words', status, {}))
  await click('generate')
  expect(await screen.findByRole('alert')).toHaveTextContent(status === 503 ? 'aiOff' : 'generateFailed')
  expect(state.toast).toHaveBeenCalledTimes(times)
})

// The next request like this one waits until it is let go.
const hold = (pattern: RegExp) => {
  const post = vi.mocked(api.post).getMockImplementation()!
  let release!: (failure?: Error) => void
  const held = new Promise<void>((resolve, reject) => { release = (failure) => (failure ? reject(failure) : resolve()) })
  let first = true
  vi.mocked(api.post).mockImplementation(async (path, body) => {
    if (first && pattern.test(path)) {
      first = false
      await held
    }
    return post(path, body)
  })
  return (failure?: Error) => act(async () => release(failure))
}

it('holds only the day that was asked about', async () => {
  show()
  await tile('Look')
  const release = hold(/suggest-options/)
  await click('generate')
  expect(button('generating')).toBeDisabled()
  await click('next')
  await tile('Later')
  expect(screen.queryByRole('button', { name: 'generating' })).not.toBeInTheDocument()
  await press('Later', 'planNamed')
  expect(posts(/plan$/)).toHaveLength(1)
  await click('generate')
  expect(posts(/suggest-options/).map(([, body]) => (body as { date: string }).date)).toEqual([TODAY, TOMORROW])
  await click('previous')
  expect(button('generating')).toBeDisabled()
  await release()
  expect(await tile('Fresh')).toBeVisible()
  expect(button('generate')).toBeEnabled()
})

it.each([['logged', undefined], ['failed', new ApiError('Down', 500, {})]])('leaves a More dialog of another day open when a wear has %s', async (_outcome, failure) => {
  show()
  await tile('Look')
  const release = hold(/wear$/)
  await press('Look', 'wore')
  await click('next')
  await press('Later', 'more')
  await release(failure)
  expect(screen.getByRole('dialog')).toBeVisible()
  expect(screen.getByRole('status', { hidden: true })).toHaveTextContent(failure ? 'onDay' : '')
})

it.each([
  ['the plan hides is rated 2 stars', [{ id: 's-two', name: 'two', outfitId: 'two', rating: 2 }]],
  ['has a piece the person does not own', [{ id: 's-shelf', name: 'shelf', unowned: ['x'], origin: 'external' }]],
  ['lost a piece that was deleted', [{ id: 's-short', name: 'short', proposed: [{ item_id: 'shirt' }, { item_id: 'gone' }] }]],
  ['has an underwear piece', [{ id: 's-under', name: 'under', items: [shirt, { id: 'briefs', type: 'underwear', name: 'Briefs' }] }]],
])('does not count an option that %s', async (_reason, extra) => {
  state.rows = [
    { id: 'plan', name: 'Two', outfitId: 'two', date: TOMORROW, origin: 'manual', rating: (extra[0] as Row).rating },
    ...[...['one', 'three'].map((id) => ({ id: `s-${id}`, name: id })), ...extra].map((row) => ({ ...row, date: TOMORROW })),
  ]
  show(`?date=${TOMORROW}`)
  await tile('one')
  await waitFor(() => expect(button('options.generateNew')).toBeEnabled())
  expect(button('generate')).toBeEnabled()
})

it('names no suggestion when it plans one of the outfits', async () => {
  state.records = [{ id: 'saved', name: 'Saved look', ready: true }]
  show(`?date=${TOMORROW}`)
  await tile('Later')
  await waitFor(async () => expect(within(await tile('Saved look')).getByRole('button', { name: 'planNamed' })).not.toHaveAttribute('aria-disabled'))
  await press('Saved look', 'planNamed')
  expect(posts(/plan$/)).toEqual([['/suggestions/plan', { outfit_id: 'saved', date: TOMORROW }]])
})

it('asks for another once the only option of the day has been planned', async () => {
  state.perDay = 1
  const post = vi.mocked(api.post).getMockImplementation()!
  vi.mocked(api.post).mockImplementation(async (path, body) => {
    if (path === '/suggestions/plan') {
      state.rows.push({ id: 'plan', name: 'Later', outfitId: 'outfit-ahead', date: TOMORROW, origin: 'manual' })
      return {}
    }
    // As the server does: a day with its one option gets no other.
    if (path === '/outfits/suggest-options' && state.rows.some((row) => row.id === 'ahead')) return []
    return post(path, body)
  })
  show(`?date=${TOMORROW}`)
  await press('Later', 'planNamed')
  expect(await screen.findByRole('button', { name: 'plannedNamed' })).toBeVisible()
  await click('options.generateNew')
  expect(await tile('Fresh')).toBeVisible()
  expect(await tile('Later')).toBeVisible()
  expect(posts(/skip$/)).toEqual([['/suggestions/ahead/skip']])
  expect(screen.queryByRole('button', { name: 'generate' })).not.toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

it.each(['generate', 'options.generateNew'])('says once that the server cannot be reached for %s', async (action) => {
  queryClient = createQueryClient()
  show()
  await tile('Look')
  // The saved outfits, then the others.
  await waitFor(() => expect(vi.mocked(api.get).mock.calls.filter(([path]) => path === '/outfit-records')).toHaveLength(2))
  await waitFor(() => expect(queryClient.isFetching()).toBe(0))
  vi.mocked(api.post).mockRejectedValue(new NetworkError('Unreachable'))
  vi.mocked(api.get).mockRejectedValue(new NetworkError('Unreachable'))
  await click(action)
  expect(await screen.findByRole('alert')).toBeVisible()
  expect(state.toast).toHaveBeenCalledExactlyOnceWith('Unreachable')
})

it('reads a day again after a request for it failed while the person was elsewhere', async () => {
  queryClient = createQueryClient()
  show()
  await tile('Look')
  const release = hold(/suggest-options/)
  await click('options.generateNew')
  await click('next')
  await tile('Later')
  await release(new ApiError('Off', 503, {}))
  await click('previous')
  expect(await screen.findByText('noSuggestions')).toBeVisible()
  expect(screen.queryByRole('link', { name: 'Look' })).not.toBeInTheDocument()
  expect(screen.getByRole('alert')).toHaveTextContent('aiOff')
})

it('gives the focus back to More when its dialog, or the note after it, closes', async () => {
  show()
  const more = within(await tile('Look')).getByRole('button', { name: 'more' })
  fireEvent.click(more)
  fireEvent.click(sheet().getByRole('button', { name: 'Close' }))
  await waitFor(() => expect(more).toHaveFocus())
  fireEvent.click(more)
  fireEvent.click(sheet().getByRole('button', { name: 'notToday' }))
  await waitFor(() => expect(sheet().getByRole('textbox')).toHaveFocus())
  fireEvent.click(sheet().getByRole('button', { name: 'cancel' }))
  await waitFor(() => expect(more).toHaveFocus())
})

it('gives the focus back to the piece after choosing one', async () => {
  show()
  await tile('Look')
  await click('baseItem.chooseItem')
  await act(async () => { fireEvent.click(sheet().getByText('take boots')) })
  await waitFor(() => expect(button('baseItem.change')).toHaveFocus())
})

it('moves the focus to the suggestions when the tile it was on has gone', async () => {
  show()
  await press('Look', 'more')
  fireEvent.click(sheet().getByRole('button', { name: 'notToday' }))
  await act(async () => { fireEvent.click(sheet().getByRole('button', { name: 'notToday' })) })
  await waitFor(() => expect(screen.queryByRole('link', { name: 'Look' })).not.toBeInTheDocument())
  await waitFor(() => expect(screen.getByRole('region', { name: 'options' })).toHaveFocus())
})

it('names the way to Today and the button for today apart', async () => {
  show(`?date=${TOMORROW}`)
  await tile('Later')
  expect(screen.getByRole('link', { name: 'today' })).toBeVisible()
  expect(button('showToday')).toBeVisible()
  expect(screen.queryByRole('button', { name: 'today' })).not.toBeInTheDocument()
})

it('tells the wind and what the weather calls for, and the layer of a piece', async () => {
  state.rows = [{ id: 'first', name: 'Look', date: TODAY, items: [{ ...shirt, layer_type: 'mid' }] }]
  show()
  await tile('Look')
  expect(await screen.findByText(/weather\.windSpeed/)).toBeVisible()
  expect(screen.getByText('weatherHints.mild')).toBeVisible()
  await press('Look', 'more')
  expect(sheet().getByText('mid_layer')).toBeVisible()
})
