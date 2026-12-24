import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { DayScreen } from '@/components/look/day/day-screen'
import { api, ApiError } from '@/lib/api'

const push = vi.hoisted(() => vi.fn())
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }), useSearchParams: () => new URLSearchParams() }))
vi.mock('@/lib/api', async (original) => ({
  ...await original<typeof import('@/lib/api')>(),
  api: { get: vi.fn(), post: vi.fn() },
}))
vi.mock('@/lib/hooks/use-user', () => ({
  useUserToday: () => () => '2026-10-24',
  useUserProfile: () => ({ data: { timezone: 'America/New_York' } }),
}))
vi.mock('@/lib/hooks/use-preferences', () => ({ usePreferences: () => ({ data: { default_occasion: 'casual' } }) }))

const options = () => screen.findByRole('region', { name: 'options' })
const tileOf = async (name: string) => (await within(await options()).findByRole('link', { name })).closest('li')!
const press = async (name: string, button: string) => fireEvent.click(within(await tileOf(name)).getByRole('button', { name: button }))
// Everything but wearing it is behind the tile's More button.
const act = async (name: string, button: string) => {
  await press(name, 'more')
  fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: button }))
}

const today = '2026-10-24'
const tomorrow = '2026-10-25'
const shoes = { id: 'shoes', name: 'Shoes', type: 'sneakers', status: 'ready' }
const socks = { id: 'socks', name: 'Socks', type: 'socks', status: 'ready' }
const boots = { id: 'boots', name: 'Boots', type: 'boots', status: 'ready' }
const greySocks = { ...socks, id: 'grey-socks', name: 'Grey socks' }
const makeOutfit = (id: string, name: string, items = [shoes, socks]) => ({
  id, name, items, feedback: null, status: 'pending', occasion: 'casual',
})
const current = makeOutfit('current-outfit', 'Today look')
const next = makeOutfit('next-outfit', 'Tomorrow look')
const generated = makeOutfit('generated-outfit', 'Generated look')
const swapped = makeOutfit('swapped-outfit', 'Swapped look', [boots, socks])
const outfitById = new Map([current, next, generated, swapped].map((outfit) => [outfit.id, outfit]))

function suggestion(id: string, outfit: typeof current, status = 'viewed', items = outfit.items, date = today) {
  return {
    id, origin: 'on_demand', outfit_id: outfit.id, status, suggested_for: date, occasion: 'work',
    proposed_items: items.map((item, position) => ({ item_id: item.id, layer_type: null, position })),
    outfit: { ...outfit, items, scheduled_for: date, occasion: 'work' },
    outfit_rating: null as number | null,
  }
}

let byDate: Record<string, ReturnType<typeof suggestion>[]>
let worn: typeof current | undefined
let ofTheDay: ReturnType<typeof suggestion>[]

function renderDay() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><DayScreen /></QueryClientProvider>)
}

beforeEach(() => {
  vi.clearAllMocks()
  byDate = {
    [today]: [suggestion('today-row', current)],
    [tomorrow]: [suggestion('tomorrow-row', next, 'suggested', next.items, tomorrow), suggestion('closed-row', swapped, 'skipped')],
  }
  worn = undefined
  ofTheDay = []
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    if (path === '/suggestions') return options!.params!.date_from ? ofTheDay : byDate[options!.params!.date] ?? []
    if (path === '/wears') {
      const day = options!.params!.date_from
      const wears = worn && day === today ? [{ wear_id: 'wear', local_date: today, outfit: worn }] : []
      return { wears, total: wears.length, page: 1, has_more: false }
    }
    if (path === '/outfits') return { outfits: [], total: 0, has_more: false }
    if (path === '/items') return { items: [boots, greySocks, shoes, socks], total: 4, page: 1, has_more: false }
    const outfit = outfitById.get(path.replace('/outfits/', ''))
    if (outfit) return outfit
    throw new ApiError('Not found', 404, {})
  })
  vi.mocked(api.post).mockImplementation(async (path, body) => {
    if (path === '/outfits/suggest-options') {
      byDate[(body as { date: string }).date].push(suggestion('generated-row', generated))
      return []
    }
    byDate[today] = []
    if (path.endsWith('/wear')) {
      const itemIds = (body as { item_ids?: string[] } | undefined)?.item_ids
      worn = itemIds?.includes('boots') ? swapped
        : itemIds?.includes('grey-socks') ? { ...current, items: [shoes, greySocks] } : current
      return { outfit_id: worn.id }
    }
    return {}
  })
})

it('shows only the selected date’s open suggestions', async () => {
  renderDay()
  await tileOf('Today look')
  fireEvent.click(screen.getByRole('button', { name: 'next' }))
  const card = await screen.findByRole('link', { name: 'Tomorrow look' })
  expect(card).toHaveAttribute('href', '/dashboard/outfits/next-outfit')
  expect(api.get).toHaveBeenCalledWith('/suggestions', expect.objectContaining({ params: { date: tomorrow, with_outfits: 'true' } }))
  expect(screen.queryByRole('link', { name: /Today look|Swapped look/ })).not.toBeInTheDocument()
  // A day ahead is planned; it cannot be logged.
  expect(screen.queryByRole('button', { name: 'wore' })).not.toBeInTheDocument()
  await press('Tomorrow look', 'planNamed')
  await waitFor(() => expect(api.post).toHaveBeenCalledExactlyOnceWith('/suggestions/plan', { outfit_id: 'next-outfit', date: tomorrow, suggestion_id: 'tomorrow-row' }))
})

it.each([['notToday', 'not-today'], ['never', 'never']])('uses the suggestion’s %s action', async (label, route) => {
  renderDay()
  await act('Today look', label)
  fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: label }))
  await waitFor(() => expect(screen.queryByRole('link', { name: /Today look/ })).not.toBeInTheDocument())
  expect(api.post).toHaveBeenCalledExactlyOnceWith(`/suggestions/today-row/${route}`)
})

it('draws each card from the list reply, asking for no outfit of its own', async () => {
  byDate[today][0].outfit_rating = 4
  byDate[today].push(suggestion('other-row', next))
  renderDay()
  expect(within(await tileOf('Today look')).getByLabelText('ratedStars')).toBeInTheDocument()
  expect(within(await tileOf('Tomorrow look')).queryByLabelText('ratedStars')).not.toBeInTheDocument()
  expect(api.get).toHaveBeenCalledWith('/suggestions', expect.objectContaining({ params: { date: today, with_outfits: 'true' } }))
  expect(vi.mocked(api.get).mock.calls.filter(([path]) => /^\/(outfits\/[^/]+$|outfit-records\/|items\/)/.test(path))).toEqual([])
})

it('logs one wear by suggestion ID', async () => {
  byDate[today].push(suggestion('other-row', next))
  ofTheDay = [suggestion('other-row', next, 'skipped'), suggestion('passed-row', generated, 'not_today')]
  renderDay()
  await press('Today look', 'wore')
  await screen.findByRole('region', { name: 'worn' })
  expect(api.post).toHaveBeenCalledExactlyOnceWith('/suggestions/today-row/wear', undefined)
  fireEvent.click(screen.getByRole('button', { name: 'replace' }))
  const picker = await screen.findByRole('dialog')
  expect(await within(picker).findByRole('button', { name: 'Tomorrow look' })).toBeVisible()
  expect(within(picker).queryByRole('button', { name: 'Generated look' })).not.toBeInTheDocument()
})

it('shows the worn outfit on an already logged day', async () => {
  byDate[today] = []
  worn = swapped
  renderDay()
  const wornSection = await screen.findByRole('region', { name: 'worn' })
  expect(within(wornSection).getByRole('link', { name: 'Swapped look' })).toBeVisible()
  expect(screen.queryByRole('button', { name: 'wore' })).not.toBeInTheDocument()
})

it('opens the outfit returned for a counting swap', async () => {
  renderDay()
  await act('Today look', 'swap')
  const dialog = screen.getByRole('dialog')
  await within(dialog).findByRole('option', { name: 'Boots' })
  fireEvent.change(within(dialog).getByRole('combobox', { name: 'Shoes' }), { target: { value: 'boots' } })
  fireEvent.click(within(dialog).getByRole('button', { name: 'wore' }))
  await waitFor(() => expect(push).toHaveBeenCalledExactlyOnceWith('/dashboard/outfits/swapped-outfit'))
  expect(api.post).toHaveBeenCalledExactlyOnceWith('/suggestions/today-row/wear', { item_ids: ['boots', 'socks'] })
})

it('shows and logs the actual ride-along pieces and keeps the same outfit open', async () => {
  byDate[today].push(suggestion('variant-row', current, 'viewed', [shoes, greySocks]))
  renderDay()
  await waitFor(() => expect(screen.getAllByRole('link', { name: 'Today look' })).toHaveLength(2))
  fireEvent.click(screen.getAllByRole('button', { name: 'more' })[1])
  expect(within(screen.getByRole('dialog')).getByText('Grey socks')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Close' }))
  fireEvent.click(screen.getAllByRole('button', { name: 'more' })[0])
  const dialog = screen.getByRole('dialog')
  expect(within(dialog).queryByText('Grey socks')).not.toBeInTheDocument()
  fireEvent.click(within(dialog).getByRole('button', { name: 'swap' }))
  await within(dialog).findByRole('option', { name: 'Grey socks' })
  fireEvent.change(within(dialog).getByRole('combobox', { name: 'Socks' }), { target: { value: 'grey-socks' } })
  fireEvent.click(within(dialog).getByRole('button', { name: 'wore' }))
  const wornSection = await screen.findByRole('region', { name: 'worn' })
  expect(within(wornSection).getByRole('link', { name: 'Today look' })).toBeVisible()
  expect(api.post).toHaveBeenCalledExactlyOnceWith('/suggestions/today-row/wear', { item_ids: ['shoes', 'grey-socks'] })
  expect(push).not.toHaveBeenCalled()
})

it('reads newly generated cards for the selected date from the list API', async () => {
  const get = vi.mocked(api.get).getMockImplementation()!
  // An answer never arrives in the same turn, so the reads after a request can join.
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    await new Promise((resolve) => setTimeout(resolve))
    return get(path, options)
  })
  renderDay()
  fireEvent.click(screen.getByRole('button', { name: 'next' }))
  await screen.findByRole('link', { name: 'Tomorrow look' })
  await waitFor(() => expect(screen.getByRole('button', { name: 'generate' })).toBeEnabled())
  fireEvent.click(screen.getByRole('button', { name: 'generate' }))
  expect(await screen.findByRole('link', { name: 'Generated look' })).toBeVisible()
  expect(api.post).toHaveBeenCalledExactlyOnceWith('/outfits/suggest-options', { date: tomorrow, occasion: 'casual', include_items: [] })
  expect(vi.mocked(api.get).mock.calls.filter(([path, options]) => path === '/suggestions' && options?.params?.date === tomorrow)).toHaveLength(2)
})
