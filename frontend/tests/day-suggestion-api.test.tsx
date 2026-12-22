import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { DayOutfits } from '@/components/day-outfits'
import { api, ApiError } from '@/lib/api'
import type { Outfit } from '@/lib/types'

const push = vi.hoisted(() => vi.fn())
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }))
vi.mock('@/lib/api', async (original) => ({
  ...await original<typeof import('@/lib/api')>(),
  api: { get: vi.fn(), post: vi.fn() },
}))
vi.mock('@/lib/hooks/use-user', () => ({
  useUserToday: () => () => '2026-10-24',
  useUserProfile: () => ({ data: { timezone: 'America/New_York' } }),
}))
vi.mock('@/lib/hooks/use-preferences', () => ({ usePreferences: () => ({ data: { default_occasion: 'casual' } }) }))
vi.mock('@/components/outfits/outfit-card', () => ({
  OutfitCard: ({ outfit }: { outfit: Outfit & { rating?: number | null } }) => (
    <a href={`/dashboard/outfits/${outfit.id}`} data-rating={outfit.rating ?? undefined} data-date={outfit.scheduled_for} data-occasion={outfit.occasion}>{outfit.name}: {outfit.items.map(({ name }) => name).join(', ')}</a>
  ),
}))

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
    id, outfit_id: outfit.id, status, suggested_for: date, occasion: 'work',
    proposed_items: items.map((item, position) => ({ item_id: item.id, layer_type: null, position })),
  }
}

let byDate: Record<string, ReturnType<typeof suggestion>[]>
let worn: typeof current | undefined
let ofTheDay: ReturnType<typeof suggestion>[]
let recordRatings: Record<string, number | null>
let unkeyedRecord: boolean

function renderDay() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><DayOutfits /></QueryClientProvider>)
}

beforeEach(() => {
  vi.clearAllMocks()
  byDate = {
    [today]: [suggestion('today-row', current)],
    [tomorrow]: [suggestion('tomorrow-row', next, 'suggested', next.items, tomorrow), suggestion('closed-row', swapped, 'skipped')],
  }
  worn = undefined
  ofTheDay = []
  recordRatings = {}
  unkeyedRecord = false
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    if (path === '/suggestions') return options!.params!.date_from ? ofTheDay : byDate[options!.params!.date] ?? []
    if (path === '/wears') {
      const day = options!.params!.date_from
      const wears = worn && day === today ? [{ wear_id: 'wear', local_date: today, outfit: worn }] : []
      return { wears, total: wears.length, page: 1, has_more: false }
    }
    if (path === '/outfits') return { outfits: [], total: 0, has_more: false }
    if (path === '/items') return { items: [boots, greySocks, shoes, socks], total: 4, page: 1, has_more: false }
    if (path === '/items/grey-socks') return greySocks
    if (path === '/outfit-records/next-outfit' && unkeyedRecord) throw new ApiError('Not found', 404, {})
    if (path.startsWith('/outfit-records/')) return { rating: recordRatings[path.replace('/outfit-records/', '')] ?? null }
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
  await screen.findByRole('link', { name: /Today look/ })
  fireEvent.click(screen.getByRole('button', { name: 'next' }))
  const card = await screen.findByRole('link', { name: /Tomorrow look/ })
  expect(card).toHaveAttribute('href', '/dashboard/outfits/next-outfit')
  expect(card).toHaveAttribute('data-date', tomorrow)
  expect(card).toHaveAttribute('data-occasion', 'work')
  expect(api.get).toHaveBeenCalledWith('/suggestions', expect.objectContaining({ params: { date: tomorrow } }))
  expect(screen.queryByRole('link', { name: /Today look|Swapped look/ })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'wore' })).toBeDisabled()
})

it.each([['notToday', 'not-today'], ['never', 'never']])('uses the suggestion’s %s action', async (label, route) => {
  renderDay()
  fireEvent.click(await screen.findByRole('button', { name: label }))
  await waitFor(() => expect(screen.queryByRole('link', { name: /Today look/ })).not.toBeInTheDocument())
  expect(api.post).toHaveBeenCalledExactlyOnceWith(`/suggestions/today-row/${route}`)
})

it('gives a suggestion card the outfit record rating', async () => {
  recordRatings = { 'current-outfit': 4 }
  renderDay()
  expect(await screen.findByRole('link', { name: /Today look/ })).toHaveAttribute('data-rating', '4')
})

it('lists every suggestion card when one outfit has no record', async () => {
  unkeyedRecord = true
  recordRatings = { 'current-outfit': 4 }
  byDate[today].push(suggestion('unkeyed-row', next))
  renderDay()
  expect(await screen.findByRole('link', { name: /Today look/ })).toHaveAttribute('data-rating', '4')
  expect(screen.getByRole('link', { name: /Tomorrow look/ })).not.toHaveAttribute('data-rating')
})

it('logs one wear by suggestion ID', async () => {
  byDate[today].push(suggestion('other-row', next))
  ofTheDay = [suggestion('other-row', next, 'skipped'), suggestion('passed-row', generated, 'not_today')]
  renderDay()
  await screen.findByRole('link', { name: /Today look/ })
  fireEvent.click(screen.getAllByRole('button', { name: 'wore' })[0])
  await screen.findByRole('heading', { name: 'worn' })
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
  const wornSection = (await screen.findByRole('heading', { name: 'worn' })).parentElement!
  expect(within(wornSection).getByRole('link', { name: 'Swapped look: Boots, Socks' })).toBeVisible()
  expect(screen.queryByRole('button', { name: 'wore' })).not.toBeInTheDocument()
})

it('opens the outfit returned for a counting swap', async () => {
  renderDay()
  fireEvent.click(await screen.findByRole('button', { name: 'swap' }))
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
  await screen.findByRole('link', { name: 'Today look: Shoes, Grey socks' })
  expect(screen.getByRole('link', { name: 'Today look: Shoes, Socks' })).toBeVisible()
  fireEvent.click(screen.getAllByRole('button', { name: 'swap' })[0])
  const dialog = screen.getByRole('dialog')
  await within(dialog).findByRole('option', { name: 'Grey socks' })
  fireEvent.change(within(dialog).getByRole('combobox', { name: 'Socks' }), { target: { value: 'grey-socks' } })
  fireEvent.click(within(dialog).getByRole('button', { name: 'wore' }))
  const wornSection = (await screen.findByRole('heading', { name: 'worn' })).parentElement!
  expect(within(wornSection).getByRole('link', { name: 'Today look: Shoes, Grey socks' })).toBeVisible()
  expect(api.post).toHaveBeenCalledExactlyOnceWith('/suggestions/today-row/wear', { item_ids: ['shoes', 'grey-socks'] })
  expect(push).not.toHaveBeenCalled()
})

it('reads newly generated cards for the selected date from the list API', async () => {
  renderDay()
  fireEvent.click(screen.getByRole('button', { name: 'next' }))
  await screen.findByRole('link', { name: /Tomorrow look/ })
  fireEvent.click(screen.getByRole('button', { name: 'generate' }))
  expect(await screen.findByRole('link', { name: /Generated look/ })).toBeVisible()
  expect(api.post).toHaveBeenCalledExactlyOnceWith('/outfits/suggest-options', { date: tomorrow, occasion: 'casual' })
  expect(vi.mocked(api.get).mock.calls.filter(([path, options]) => path === '/suggestions' && options?.params?.date === tomorrow)).toHaveLength(2)
})
