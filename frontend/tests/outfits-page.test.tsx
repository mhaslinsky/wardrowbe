import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { ReactNode } from 'react'
import { toast } from 'sonner'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import OutfitsPage from '@/app/dashboard/outfits/page'
import { api, ApiError } from '@/lib/api'
import { createQueryClient } from '@/lib/query-client'

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn(), back: vi.fn() }),
  usePathname: () => '/dashboard/outfits',
  useSearchParams: () => new URLSearchParams(window.location.search),
}))
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  api: { get: vi.fn(), post: vi.fn() },
}))

vi.mock('next-intl', () => ({
  useLocale: () => 'en',
  useTranslations: () =>
    Object.assign(
      (key: string, values?: { count?: number }) => (values?.count === undefined ? key : `${key} ${values.count}`),
      { has: () => true },
    ),
}))

const piece = { id: 'tee', type: 't-shirt', name: 'Tee', needs_wash: false, image_url: '/tee.jpg' }
const record = (id: string, extra: object = {}) => ({
  id, name: id, occasion: 'casual', card_image_url: null, pieces: [piece], rating: null, wears: [], ...extra,
})

let records = [record('Blue day')]
let count: number | null = null

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  client.setQueryData(['user-profile'], { timezone: 'UTC' })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

const at = (query: string) => window.history.replaceState({}, '', `/dashboard/outfits${query && `?${query}`}`)
const asked = () =>
  vi.mocked(api.get).mock.calls.map(([, options]) => (options as { params: Record<string, string> }).params)
const lastAsked = () => asked().at(-1)
const row = (name: string) => within(screen.getByRole('group', { name: 'list.groups' })).getByRole('button', { name })
const openFilter = () => {
  fireEvent.click(screen.getByRole('button', { name: /^(filter|list\.filterCount \d+)$/ }))
  return screen.getByRole('region', { name: 'filter' })
}
const base = { page: '1', page_size: '30' }

beforeEach(() => {
  at('')
  records = [record('Blue day')]
  count = null
  window.scrollTo = vi.fn()
  window.sessionStorage.clear()
  window.localStorage.clear()
  vi.mocked(api.get).mockReset()
  vi.mocked(api.get).mockImplementation(async () => ({
    outfits: records, total: count ?? records.length, page: 1, page_size: 30, has_more: false,
  }))
})

describe('the Outfits page', () => {
  it.each([
    ['filters.readyToWear', { view: 'collection', ready_to_wear: 'true' }, 'filter=ready'],
    ['filters.toRate', { view: 'to-rate' }, 'filter=to-rate'],
    ['filters.lookbook', { view: 'all', is_lookbook: 'true' }, 'filter=my-looks'],
    ['filters.worn', { view: 'all', worn: 'true' }, 'filter=worn'],
  ])('asks for %s alone', async (word, params, query) => {
    render(<OutfitsPage />, { wrapper })
    await screen.findByText('Blue day')
    fireEvent.click(row(word))
    await waitFor(() => expect(lastAsked()).toEqual({ ...base, ...params }))
    expect(window.location.search).toBe(`?${query}`)
    expect(row(word)).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(row('filters.all'))
    expect(window.location.search).toBe('')
  })

  it.each([
    ['filters.replacements', { view: 'all', is_replacement: 'true' }],
    ['list.fromAi', { view: 'all', source: 'scheduled,on_demand' }],
    ['filters.readyToWear', { view: 'collection', ready_to_wear: 'true' }],
  ])('narrows by %s alone under Filter', async (name, params) => {
    render(<OutfitsPage />, { wrapper })
    await screen.findByText('Blue day')
    fireEvent.click(within(openFilter()).getByRole('button', { name }))
    await waitFor(() => expect(lastAsked()).toEqual({ ...base, ...params }))
  })

  it.each([
    ['filter=ai', { view: 'all', source: 'scheduled,on_demand' }],
    ['filter=replacements', { view: 'all', is_replacement: 'true' }],
  ])('keeps the old link %s working', async (query, params) => {
    at(query)
    render(<OutfitsPage />, { wrapper })
    await waitFor(() => expect(asked()).toContainEqual({ ...base, ...params }))
  })

  it('keeps the name link tall enough to press at every width', async () => {
    render(<OutfitsPage />, { wrapper })
    const link = await screen.findByRole('link', { name: 'Blue day' })
    expect(link).toHaveClass('min-h-11')
    expect(link).not.toHaveClass('lg:min-h-0')
  })

  it('keeps ready to wear together with another word', async () => {
    at('filter=worn')
    render(<OutfitsPage />, { wrapper })
    await screen.findByText('Blue day')
    fireEvent.click(within(openFilter()).getByRole('button', { name: 'filters.readyToWear' }))
    await waitFor(() => expect(lastAsked()).toEqual({ ...base, view: 'all', worn: 'true', ready_to_wear: 'true' }))
  })

  it('keeps the filters and the place on the way back from an outfit', async () => {
    at('filter=worn&ai=true')
    const first = render(<OutfitsPage />, { wrapper })
    await screen.findByText('Blue day')
    Object.defineProperty(window, 'scrollY', { value: 700, configurable: true })
    fireEvent.scroll(window)
    const entry = window.history.state
    const address = window.location.search
    first.unmount()
    Object.defineProperty(window, 'scrollY', { value: 0, configurable: true })
    window.history.replaceState(entry, '', `/dashboard/outfits${address}`)

    render(<OutfitsPage />, { wrapper })
    await waitFor(() => expect(window.scrollTo).toHaveBeenCalledWith(0, 700))
    expect(row('filters.worn')).toHaveAttribute('aria-pressed', 'true')
    expect(asked()).toContainEqual({ ...base, view: 'all', worn: 'true', source: 'scheduled,on_demand' })
  })

  it('shows the pieces of an outfit that has no picture, and links the name to its page', async () => {
    records = [record('Blue day', { rating: 4, wears: [{}, {}] })]
    const { container } = render(<OutfitsPage />, { wrapper })
    expect(await screen.findByRole('link', { name: 'Blue day' })).toHaveAttribute('href', '/dashboard/outfits/Blue day')
    expect(container.querySelector('li img')?.getAttribute('src')).toContain('tee.jpg')
    expect(screen.getByRole('img', { name: 'ratedStars' })).toBeInTheDocument()
    expect(screen.getByText('wearCount 2')).toBeInTheDocument()
  })

  it('shows the outfit picture in place of the pieces', async () => {
    records = [record('Blue day', { card_image_url: '/own.jpg' })]
    const { container } = render(<OutfitsPage />, { wrapper })
    await screen.findByText('Blue day')
    const images = Array.from(container.querySelectorAll('li img'), (image) => image.getAttribute('src'))
    expect(images).toEqual(['/own.jpg'])
    expect(container.querySelector('li img')).toHaveClass('object-contain')
    expect(container.querySelector('li img')).not.toHaveClass('object-cover')
  })

  it('tells apart two outfits that differ only in the shirt under a layer', async () => {
    const wearing = (id: string, type: string) => ({ ...piece, id, type, image_url: `/${id}.jpg` })
    const under = (shirt: string) => [wearing('coat', 'jacket'), wearing(shirt, 't-shirt'), wearing('jeans', 'jeans'), wearing('boots', 'boots')]
    records = [record('One', { pieces: under('white') }), record('Two', { pieces: under('black') })]
    render(<OutfitsPage />, { wrapper })
    await screen.findByText('Two')
    const [one, two] = screen.getAllByRole('listitem').map((tile) =>
      Array.from(tile.querySelectorAll('img'), (image) => image.getAttribute('src')!.match(/(white|black)\.jpg/)?.[1]).filter(Boolean),
    )
    expect(one).toEqual(['white'])
    expect(two).toEqual(['black'])
  })

  it('stops a long name after two lines, inside a link big enough for a finger', async () => {
    render(<OutfitsPage />, { wrapper })
    const link = await screen.findByRole('link', { name: 'Blue day' })
    expect(link).toHaveClass('min-h-11')
    expect(link).not.toHaveClass('line-clamp-2')
    expect(within(link).getByText('Blue day')).toHaveClass('line-clamp-2')
  })

  it.each([
    ['', 'empty.all'],
    ['filter=ready', 'empty.ready'],
    ['filter=to-rate', 'empty.toRate'],
    ['filter=my-looks', 'empty.myLooks'],
    ['filter=worn', 'empty.worn'],
    ['replacements=true', 'empty.replacements'],
    ['filter=worn&ai=true', 'list.noMatch'],
    ['search=none', 'list.noMatch'],
  ])('says why the list at "%s" is empty', async (query, message) => {
    records = []
    at(query)
    render(<OutfitsPage />, { wrapper })
    expect(await screen.findByText(message)).toBeInTheDocument()
    expect(screen.queryAllByRole('listitem')).toHaveLength(0)
  })

  it('counts what the list holds', async () => {
    at('filter=worn')
    vi.mocked(api.get).mockImplementation(async (_path, options) => {
      const outfits = (options as { params: Record<string, string> }).params.worn
        ? [record('One')]
        : [record('One'), record('Two')]
      return { outfits, total: outfits.length, page: 1, page_size: 30, has_more: false }
    })
    render(<OutfitsPage />, { wrapper })
    await screen.findByText('One')
    expect(screen.getAllByRole('listitem')).toHaveLength(1)
    await waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('build.outfits2'))
    expect(within(openFilter()).getByRole('button', { name: 'list.show 1' })).toBeInTheDocument()
  })

  it('searches under any word, by name or occasion', async () => {
    render(<OutfitsPage />, { wrapper })
    fireEvent.click(screen.getByRole('button', { name: 'search' }))
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'Lounge' } })
    await waitFor(() =>
      expect(lastAsked()).toEqual({ ...base, view: 'collection', search: 'Lounge', occasions: 'lounge' }),
    )
  })
})

describe('a delete that does not go through', () => {
  const many = Array.from({ length: 101 }, (_, index) => record(`o${index}`))
  const done = { deleted: 100, failed: 0, errors: [] }

  it.each([
    ['the proxy fails on the first batch', [], 502, 'info', 'bulkActions.deleteUnknown'],
    ['the proxy fails after a first batch', [done], 502, 'info', 'bulkActions.deleteUnknown'],
    ['the server refuses the first batch', [], 409, 'error', 'bulkActions.deleteError'],
    ['the server refuses after a first batch', [done], 409, 'info', 'bulkActions.deletedSome'],
  ] as const)('says what is known when %s', async (_, answers, status, kind, line) => {
    at('filter=worn')
    vi.mocked(api.get).mockImplementation(async (_path, options) => {
      const size = Number((options as { params: Record<string, string> }).params.page_size)
      const page = Number((options as { params: Record<string, string> }).params.page)
      return { outfits: many.slice((page - 1) * size, page * size), total: many.length, page, page_size: size, has_more: false }
    })
    vi.mocked(api.post).mockReset()
    for (const answer of answers) vi.mocked(api.post).mockResolvedValueOnce(answer)
    vi.mocked(api.post).mockRejectedValueOnce(new ApiError('no', status, undefined))
    const said = { info: vi.spyOn(toast, 'info'), error: vi.spyOn(toast, 'error') }
    said.info.mockClear()
    said.error.mockClear()

    render(<OutfitsPage />, { wrapper })
    await screen.findByText('o0')
    fireEvent.keyDown(screen.getByRole('button', { name: 'list.menu' }), { key: 'Enter' })
    fireEvent.click(await screen.findByRole('menuitem', { name: 'bulkActions.select' }))
    fireEvent.click(screen.getByText(/^selectAll/))
    fireEvent.click(screen.getByText(/^bulkActions.selectAllMatching/, { selector: 'button' }))
    fireEvent.click(screen.getByLabelText(/^delete/, { selector: 'button' }))
    fireEvent.click(screen.getByText(/^delete/, { selector: 'button' }))

    await waitFor(() =>
      expect(said[kind]).toHaveBeenCalledWith(line === 'bulkActions.deleteError' ? line : `${line} ${answers.length * 100}`),
    )
    expect(said[kind === 'info' ? 'error' : 'info']).not.toHaveBeenCalled()
    const deleted = vi.mocked(api.post).mock.invocationCallOrder.at(-1)!
    await waitFor(() =>
      expect(vi.mocked(api.get).mock.invocationCallOrder.at(-1)!).toBeGreaterThan(deleted),
    )
  })
})

const paged = (all: ReturnType<typeof record>[]) =>
  vi.mocked(api.get).mockImplementation(async (_path, options) => {
    const { params } = options as { params: Record<string, string> }
    const size = Number(params.page_size)
    const page = Number(params.page)
    return { outfits: all.slice((page - 1) * size, page * size), total: all.length, page, page_size: size, has_more: page * size < all.length }
  })
const numbered = (length: number) => Array.from({ length }, (_, index) => record(`o${index}`))
const startSelecting = () => {
  fireEvent.keyDown(screen.getByRole('button', { name: 'list.menu' }), { key: 'Enter' })
  fireEvent.click(screen.getByRole('menuitem', { name: 'bulkActions.select' }))
}
const picked = () => screen.queryAllByRole('checkbox', { checked: true })

describe('what is kept between views and visits', () => {
  it('loads a page beyond those a new visit already holds', async () => {
    paged(numbered(61))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
    const shared = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
    const first = render(<OutfitsPage />, { wrapper: shared })
    await screen.findByText('o0')
    fireEvent.click(screen.getByRole('button', { name: 'loadMore' }))
    await screen.findByText('o30')
    first.unmount()
    window.history.pushState({}, '', '/dashboard/outfits')

    render(<OutfitsPage />, { wrapper: shared })
    expect(await screen.findByText('o30')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'loadMore' }))
    expect(await screen.findByText('o60')).toBeInTheDocument()
  })

  it('drops the picks when another word is chosen', async () => {
    at('filter=to-rate')
    render(<OutfitsPage />, { wrapper })
    await screen.findByText('Blue day')
    startSelecting()
    fireEvent.click(screen.getByRole('checkbox'))
    expect(picked()).toHaveLength(1)
    fireEvent.click(row('filters.worn'))
    await screen.findByText('Blue day')
    await waitFor(() => expect(picked()).toHaveLength(0))
  })

  it('offers no select all matching, and keeps no pick, across search words still settling', async () => {
    at('filter=worn')
    paged(numbered(61))
    render(<OutfitsPage />, { wrapper })
    await screen.findByText('o0')
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      fireEvent.click(screen.getByRole('button', { name: 'search' }))
      fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'blue' } })
      startSelecting()
      fireEvent.click(screen.getByText(/^selectAll/))
      expect(picked()).toHaveLength(30)
      expect(screen.queryByText(/^bulkActions.selectAllMatching/)).not.toBeInTheDocument()
      act(() => vi.advanceTimersByTime(300))
      expect(picked()).toHaveLength(0)
    } finally {
      vi.useRealTimers()
    }
  })

  it('keeps the Ready filter while the word Ready to wear stands for it', async () => {
    at('filter=my-looks&ready=true')
    render(<OutfitsPage />, { wrapper })
    await screen.findByText('Blue day')
    fireEvent.click(row('filters.readyToWear'))
    fireEvent.click(row('filters.lookbook'))
    expect(window.location.search).toBe('?filter=my-looks&ready=true')
    await screen.findByText('Blue day')
    expect(asked()).not.toContainEqual({ ...base, view: 'all', is_lookbook: 'true' })
  })

  it('writes no pages of the old search down for words still settling', async () => {
    paged(numbered(61))
    render(<OutfitsPage />, { wrapper })
    await screen.findByText('o0')
    fireEvent.click(screen.getByRole('button', { name: 'loadMore' }))
    await screen.findByText('o30')
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      fireEvent.click(screen.getByRole('button', { name: 'search' }))
      fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'blue' } })
      expect(screen.queryByRole('button', { name: 'loadMore' })).not.toBeInTheDocument()
      fireEvent.scroll(window)
      const kept = Object.values(JSON.parse(window.sessionStorage.getItem('outfits-places')!)) as { view: string; pages: number }[]
      expect(kept.filter((place) => place.view.includes('blue')).map((place) => place.pages)).toEqual([1])
    } finally {
      vi.useRealTimers()
    }
  })

  it('keeps the place of another search until that search is the list shown', async () => {
    at('search=blue')
    render(<OutfitsPage />, { wrapper })
    await screen.findByText('Blue day')
    window.sessionStorage.setItem(
      'outfits-places',
      JSON.stringify({ red: { view: JSON.stringify(['all', 'red', []]), pages: 1, top: 500 } }),
    )
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      act(() => {
        window.history.replaceState({ listEntry: { path: '/dashboard/outfits', id: 'red' } }, '', '/dashboard/outfits?search=red')
        window.dispatchEvent(new PopStateEvent('popstate'))
      })
      expect(window.scrollTo).not.toHaveBeenCalledWith(0, 500)
      act(() => vi.advanceTimersByTime(300))
    } finally {
      vi.useRealTimers()
    }
    await waitFor(() => expect(window.scrollTo).toHaveBeenCalledWith(0, 500))
  })

  it('returns to the place in a list that has since become shorter', async () => {
    paged(numbered(61))
    const first = render(<OutfitsPage />, { wrapper })
    await screen.findByText('o0')
    fireEvent.click(screen.getByRole('button', { name: 'loadMore' }))
    await screen.findByText('o30')
    Object.defineProperty(window, 'scrollY', { value: 900, configurable: true })
    fireEvent.scroll(window)
    first.unmount()
    Object.defineProperty(window, 'scrollY', { value: 0, configurable: true })
    paged(numbered(1))

    render(<OutfitsPage />, { wrapper })
    await waitFor(() => expect(window.scrollTo).toHaveBeenCalledWith(0, 900))
  })

  it('ignores the history entry another page left', async () => {
    window.history.replaceState({ listEntry: { path: '/dashboard/wardrobe', id: 'theirs' } }, '', '/dashboard/outfits')
    window.sessionStorage.setItem(
      'outfits-places',
      JSON.stringify({ theirs: { view: JSON.stringify(['all', '', []]), pages: 1, top: 500 } }),
    )
    render(<OutfitsPage />, { wrapper })
    await screen.findByText('Blue day')
    expect(window.scrollTo).not.toHaveBeenCalledWith(0, 500)
    expect(window.history.state.listEntry.path).toBe('/dashboard/outfits')
  })

  it('says a stopped delete once, with the client the app uses', async () => {
    at('filter=worn')
    vi.mocked(api.post).mockReset()
    vi.mocked(api.post).mockRejectedValueOnce(new ApiError('Bad Gateway', 502, undefined))
    const info = vi.spyOn(toast, 'info')
    const error = vi.spyOn(toast, 'error')
    info.mockClear()
    error.mockClear()
    const client = createQueryClient()
    render(<OutfitsPage />, {
      wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
    })
    await screen.findByText('Blue day')
    startSelecting()
    fireEvent.click(screen.getByRole('checkbox'))
    fireEvent.click(screen.getByLabelText(/^delete/, { selector: 'button' }))
    fireEvent.click(screen.getByText(/^delete/, { selector: 'button' }))
    await waitFor(() => expect(info).toHaveBeenCalledWith('bulkActions.deleteUnknown 0'))
    expect(error).not.toHaveBeenCalled()
  })
})
