import { readdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { toast } from 'sonner'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import WardrobePage from '@/app/dashboard/wardrobe/page'
import { api, ApiError } from '@/lib/api'
import type { Item } from '@/lib/types'
import { emptyApiGet } from './api-mocks'

// The address is the window's own, so that Back and replace move what the screen reads.
const router = vi.hoisted(() => {
  const listeners = new Set<() => void>()
  const changed = () => listeners.forEach((listener) => listener())
  return {
    subscribe: (listener: () => void) => {
      listeners.add(listener)
      window.addEventListener('popstate', listener)
      return () => {
        listeners.delete(listener)
        window.removeEventListener('popstate', listener)
      }
    },
    replace: vi.fn((url: string) => {
      window.history.replaceState(null, '', url)
      changed()
    }),
  }
})
const replace = router.replace
vi.mock('next/navigation', async () => {
  const { useMemo, useSyncExternalStore } = await import('react')
  return {
    useRouter: () => ({ push: vi.fn(), replace: router.replace, prefetch: vi.fn(), back: vi.fn() }),
    usePathname: () => '/dashboard/wardrobe',
    useSearchParams: () => {
      const query = useSyncExternalStore(router.subscribe, () => window.location.search)
      return useMemo(() => new URLSearchParams(query), [query])
    },
  }
})
const at = (query: string) => window.history.replaceState(null, '', `/dashboard/wardrobe?${query}`)
vi.mock('@/lib/hooks/use-features', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/hooks/use-features')>()),
  useFeatures: () => ({ data: { photo_redraw: true } }),
}))
vi.unmock('next-intl')
vi.mock('sonner', () => ({ toast: { success: vi.fn(), info: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  setAccessToken: vi.fn(),
}))

const english = resolve(__dirname, '..', 'messages', 'en')
const messages = Object.fromEntries(
  readdirSync(english).map((file) => [
    file.replace('.json', ''),
    JSON.parse(readFileSync(resolve(english, file), 'utf8')),
  ]),
)

function item(id: string, extra: Partial<Item> = {}): Item {
  return {
    id, name: `Shirt ${id}`, brand: 'Uniqlo', type: 'shirt', status: 'ready', is_archived: false,
    tags: {}, images: [], wear_count: 3, quantity: 1, updated_at: '2026-01-01T00:00:00Z',
    ...extra,
  } as unknown as Item
}

let stored: Item[] = []
let listed: Record<string, string>[] = []

beforeEach(() => {
  replace.mockClear()
  window.history.replaceState(null, '', '/dashboard/wardrobe')
  window.localStorage.clear()
  window.sessionStorage.clear()
  window.scrollTo = vi.fn()
  stored = [item('i1'), item('i2')]
  listed = []
  vi.mocked(api.get).mockReset()
  vi.mocked(api.get).mockImplementation(((path: string, options?: { params?: Record<string, string> }) => {
    if (path === '/items') {
      const params = options?.params ?? {}
      // The title's count asks for one piece; only the list itself is recorded.
      if (params.page_size !== '1') listed.push(params)
      const size = Number(params.page_size)
      const start = (Number(params.page) - 1) * size
      return Promise.resolve({
        items: stored.slice(start, start + size), total: stored.length,
        page: Number(params.page), page_size: size, has_more: start + size < stored.length,
      })
    }
    if (path === '/considering') return Promise.resolve([{}, {}, {}, {}])
    if (path.endsWith('/wear-stats')) return Promise.resolve({ wear_by_month: {}, total_wears: 0 })
    const found = stored.find((one) => path === `/items/${one.id}`)
    return found ? Promise.resolve(found) : emptyApiGet(path)
  }) as typeof api.get)
})

function open(staleTime = 0) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime } } })
  const view = render(
    <QueryClientProvider client={client}>
      <NextIntlClientProvider locale="en" messages={messages} onError={() => {}}>
        <WardrobePage />
      </NextIntlClientProvider>
    </QueryClientProvider>,
  )
  return { ...view, client }
}

const button = (name: string | RegExp) => screen.getByRole('button', { name })
const asked = () => listed[listed.length - 1]

async function menu(entry: string) {
  fireEvent.keyDown(button('More closet actions'), { key: 'Enter' })
  fireEvent.click(await screen.findByRole('menuitem', { name: entry }))
}

describe('the closet list', () => {
  it('shows brand, name and times worn, with both titles counted', async () => {
    open()
    const tile = (await screen.findByText('Shirt i1')).closest('li') as HTMLElement

    expect(within(tile).getByText('Uniqlo')).toBeInTheDocument()
    expect(within(tile).getByText('Worn 3')).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: /^Closet\s*2$/ })).toBeInTheDocument()
    expect(await screen.findByRole('link', { name: /^Wishlist\s*4$/ })).toHaveAttribute('href', '/dashboard/considering')
  })

  it('narrows to a group and back to all', async () => {
    open()
    await screen.findByText('Shirt i1')
    expect(asked().group).toBeUndefined()

    fireEvent.click(button('Bottoms'))
    await waitFor(() => expect(asked().group).toBe('bottoms'))
    expect(button('Bottoms')).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(button('All'))
    expect(button('All')).toHaveAttribute('aria-pressed', 'true')
  })

  it('searches from the bar and drops the words when the box is closed', async () => {
    open()
    await screen.findByText('Shirt i1')
    fireEvent.click(button('Search'))
    const box = screen.getByRole('searchbox', { name: 'Search items...' })
    expect(box).toHaveFocus()

    fireEvent.change(box, { target: { value: 'blue tee' } })
    await waitFor(() => expect(asked().search).toBe('blue tee'))

    listed = []
    fireEvent.click(button('Close search'))
    expect(screen.queryByRole('searchbox')).not.toBeInTheDocument()
    await waitFor(() => expect(asked()).toBeDefined())
    expect(asked().search).toBeUndefined()
  })

  it('opens the search box for the top bar link', async () => {
    at('find=1')
    open()

    await waitFor(() => expect(screen.getByRole('searchbox')).toHaveFocus())
  })

  it.each([
    ['nothing remembered', null, '', { sort_by: 'wear_count', sort_order: 'desc' }],
    ['a remembered order', '6', '', { sort_by: 'name', sort_order: 'asc' }],
    ['a linked order', '6', 'sort=0', { sort_by: 'created_at', sort_order: 'desc' }],
    ['a broken remembered order', '99', '', { sort_by: 'wear_count', sort_order: 'desc' }],
  ])('orders by %s', async (_, saved, query, expected) => {
    if (saved) window.localStorage.setItem('closet-sort', saved)
    if (query) at(query)
    open()
    await screen.findByText('Shirt i1')

    expect(asked()).toMatchObject(expected)
  })

  it('switches two and three across and remembers it', async () => {
    const first = open()
    await screen.findByText('Shirt i1')
    expect(screen.getByRole('list')).toHaveClass('grid-cols-2')

    fireEvent.click(button('View 2'))
    expect(screen.getByRole('list')).toHaveClass('grid-cols-3', 'lg:grid-cols-5')

    first.unmount()
    open()
    await screen.findByText('Shirt i1')
    expect(screen.getByRole('list')).toHaveClass('grid-cols-3')
  })

  const scrollTo = (top: number) => {
    Object.defineProperty(window, 'scrollY', { configurable: true, value: top })
    fireEvent.scroll(window)
  }
  const newEntry = () => window.history.pushState(null, '', '/dashboard/wardrobe')
  async function back() {
    const arrived = new Promise((resolve) => window.addEventListener('popstate', resolve, { once: true }))
    window.history.back()
    await arrived
  }

  it('returns each history entry to its own place, and starts a link at the top', async () => {
    stored = Array.from({ length: 31 }, (_, index) => item(`p${index}`))
    newEntry()
    const first = open()
    await screen.findByText('Shirt p0')
    fireEvent.click(button('Load More'))
    await screen.findByText('Shirt p30')
    scrollTo(1200)
    first.unmount()

    newEntry()
    const second = open()
    await screen.findByText('Shirt p0')
    expect(screen.queryByText('Shirt p30')).not.toBeInTheDocument()
    expect(window.scrollTo).not.toHaveBeenCalled()
    scrollTo(300)
    second.unmount()

    const third = open()
    await waitFor(() => expect(window.scrollTo).toHaveBeenCalledWith(0, 300))
    third.unmount()

    await back()
    open()
    await screen.findByText('Shirt p30')
    await waitFor(() => expect(window.scrollTo).toHaveBeenCalledWith(0, 1200))
  })

  it('starts a changed view at the top', async () => {
    open()
    await screen.findByText('Shirt i1')
    expect(window.scrollTo).not.toHaveBeenCalled()

    fireEvent.click(button('Tops'))

    await waitFor(() => expect(window.scrollTo).toHaveBeenCalledWith(0, 0))
  })

  it('keeps the search box in view while its words narrow the closet', async () => {
    open()
    await screen.findByText('Shirt i1')
    fireEvent.click(button('Search'))
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'tee' } })

    fireEvent.click(button('Filter'))
    fireEvent.click(button('Filter'))

    expect(screen.getByRole('searchbox')).toHaveValue('tee')
  })

  it('puts the controls before the pieces, and moves focus with the Filter panel', async () => {
    open()
    const tile = await screen.findByText('Shirt i1')
    const before = (one: Element) => one.compareDocumentPosition(tile) & Node.DOCUMENT_POSITION_FOLLOWING
    expect(before(button('Search'))).toBeTruthy()

    fireEvent.click(button('Filter'))
    const panel = screen.getByRole('region', { name: 'Filter' })
    expect(panel).toHaveFocus()
    expect(before(panel)).toBeTruthy()

    fireEvent.keyDown(panel, { key: 'Escape' })
    expect(button('Filter')).toHaveFocus()

    await menu('Select')
    expect(before(button('Done selecting'))).toBeTruthy()
  })

  it('names the words in the Filter panel and clears them there', async () => {
    open()
    await screen.findByText('Shirt i1')
    fireEvent.click(button('Search'))
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'tee' } })
    fireEvent.click(button('Filter'))
    const panel = screen.getByRole('region', { name: 'Filter' })
    expect(within(panel).getByText('Search: tee')).toBeInTheDocument()

    listed = []
    fireEvent.click(within(panel).getByRole('button', { name: 'Clear' }))

    expect(within(panel).queryByText('Search: tee')).not.toBeInTheDocument()
    await waitFor(() => expect(asked()).toBeDefined())
    expect(asked().search).toBeUndefined()
  })

  it('takes the Closet link to the top as its own entry, and Back to the earlier place', async () => {
    stored = Array.from({ length: 31 }, (_, index) => item(`p${index}`))
    newEntry()
    open()
    render(<a href="/dashboard/wardrobe">bar link</a>)
    await screen.findByText('Shirt p0')
    fireEvent.click(button('Load More'))
    await screen.findByText('Shirt p30')
    scrollTo(1200)

    const followed = fireEvent.click(screen.getByRole('link', { name: 'bar link' }))

    expect(followed).toBe(false)
    expect(window.scrollTo).toHaveBeenLastCalledWith(0, 0)
    await waitFor(() => expect(screen.queryByText('Shirt p30')).not.toBeInTheDocument())
    scrollTo(0)
    await act(back)
    await screen.findByText('Shirt p30')
    await waitFor(() => expect(window.scrollTo).toHaveBeenLastCalledWith(0, 1200))
  })

  it('keeps each history entry its own filters and place through the Closet link', async () => {
    stored = Array.from({ length: 31 }, (_, index) => item(`p${index}`))
    newEntry()
    open()
    render(<a href="/dashboard/wardrobe">bar link</a>)
    await screen.findByText('Shirt p0')
    fireEvent.click(button('Load More'))
    await screen.findByText('Shirt p30')
    scrollTo(1200)
    fireEvent.click(screen.getByRole('link', { name: 'bar link' }))
    scrollTo(0)
    fireEvent.click(button('Tops'))
    await waitFor(() => expect(asked().group).toBe('tops'))

    await act(back)

    await waitFor(() => expect(button('All')).toHaveAttribute('aria-pressed', 'true'))
    expect(window.location.search).not.toContain('group')
    await screen.findByText('Shirt p30')
    await waitFor(() => expect(window.scrollTo).toHaveBeenLastCalledWith(0, 1200))
  })

  it('ends a selection when the Closet link is pressed', async () => {
    open()
    render(<a href="/dashboard/wardrobe">bar link</a>)
    await screen.findByText('Shirt i1')
    await menu('Select')
    fireEvent.click(screen.getByRole('checkbox', { name: 'Shirt i1' }))

    fireEvent.click(screen.getByRole('link', { name: 'bar link' }))

    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
  })

  it('keeps a linked default order over the remembered one', async () => {
    window.localStorage.setItem('closet-sort', '6')
    at('sort=4')
    open()
    await screen.findByText('Shirt i1')

    expect(asked()).toMatchObject({ sort_by: 'wear_count' })
    expect(replace).not.toHaveBeenCalled()
  })

  it.each([
    ['a piece is being analyzed', 'processing', ['1', '2']],
    ['nothing is being analyzed', 'ready', []],
  ])('asks again for every open page together when %s', async (_, status, pages) => {
    stored = Array.from({ length: 31 }, (_, index) => item(`p${index}`, index === 0 ? { status } as Partial<Item> : {}))
    vi.useFakeTimers()
    // Testing Library's own waiting does not step Vitest's clock.
    const settle = () => act(() => vi.advanceTimersByTimeAsync(10))
    try {
      open()
      await settle()
      expect(screen.getByText('Shirt p0')).toBeInTheDocument()
      fireEvent.click(button('Load More'))
      await settle()
      expect(screen.getByText('Shirt p30')).toBeInTheDocument()
      listed = []

      await act(() => vi.advanceTimersByTimeAsync(5_000))

      expect(listed.map((params) => params.page).sort()).toEqual(pages)
    } finally {
      vi.useRealTimers()
    }
  })

  it('loads the open pages again when page one brings a new total', async () => {
    stored = Array.from({ length: 31 }, (_, index) => item(`p${index}`))
    const { client } = open()
    await screen.findByText('Shirt p0')
    fireEvent.click(button('Load More'))
    await screen.findByText('Shirt p30')
    stored = [item('new'), ...stored]
    listed = []

    await act(() => client.refetchQueries({
      predicate: (query) => query.queryKey[0] === 'items' && query.queryKey[2] === 1 && query.queryKey[3] === 30,
    }))

    // The piece pushed off page one is only on a page two that was asked for again.
    await waitFor(() => expect(listed.some((params) => params.page === '2')).toBe(true))
    expect(await screen.findByText('Shirt p29')).toBeInTheDocument()
  })

  it('keeps loading when the next page was already in memory', async () => {
    const watching: IntersectionObserverCallback[] = []
    vi.mocked(global.IntersectionObserver).mockImplementation(function (callback: IntersectionObserverCallback) {
      const disconnect = () => watching.splice(watching.indexOf(callback) >>> 0, 1)
      return { observe: () => watching.push(callback), unobserve: vi.fn(), disconnect } as unknown as IntersectionObserver
    })
    stored = Array.from({ length: 61 }, (_, index) => item(`p${index}`))
    const { client } = open(Infinity)
    await screen.findByText('Shirt p0')
    client.setQueryData(
      ['items', { is_archived: false, sort_by: 'wear_count', sort_order: 'desc' }, 2, 30],
      { items: stored.slice(30, 60), total: 61, page: 2, page_size: 30, has_more: true },
    )
    const reach = () => act(async () => {
      watching[watching.length - 1]?.([{ isIntersecting: true } as IntersectionObserverEntry], {} as IntersectionObserver)
    })

    await reach()
    await screen.findByText('Shirt p59')
    await reach()

    expect(await screen.findByText('Shirt p60')).toBeInTheDocument()
  })

  it('opens the box for the top bar on the closet, ending a selection', async () => {
    open()
    await screen.findByText('Shirt i1')
    await menu('Select')

    fireEvent(window, new Event('closet-search'))

    await waitFor(() => expect(screen.getByRole('searchbox')).toHaveFocus())
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
  })

  it('offers to add the first piece to an empty closet', async () => {
    stored = []
    open()

    expect(await screen.findByRole('button', { name: 'Add First Item' })).toBeInTheDocument()
  })

  it('says a group is empty and leads back to all', async () => {
    stored = []
    at('group=shoes')
    open()
    await screen.findByText('Nothing in this group.')

    fireEvent.click(button('Show all'))

    expect(button('All')).toHaveAttribute('aria-pressed', 'true')
  })

  it('opens the piece a link names', async () => {
    at('item=i2')
    open()

    expect(await screen.findByRole('dialog')).toHaveTextContent('Shirt i2')
  })

  it('opens Add Item from the title menu', async () => {
    open()
    await screen.findByText('Shirt i1')

    await menu('Add Item')

    expect(await screen.findByRole('dialog')).toHaveTextContent('Add Items')
  })
})

describe('selecting several', () => {
  const actions = ['Re-analyze', 'Rotate left', 'Rotate right', 'Redraw photo', 'Remove background', 'Export', 'Delete']
  const names = () => screen.getAllByRole('button').map((one) => one.getAttribute('aria-label'))

  it('starts from the menu, picks by photo or checkbox, and offers every bulk action', async () => {
    open()
    await screen.findByText('Shirt i1')
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()

    await menu('Select')
    fireEvent.click(screen.getByText('Shirt i1').closest('li')!.firstElementChild!)
    fireEvent.click(screen.getByRole('checkbox', { name: 'Shirt i2' }))

    expect(screen.getByRole('checkbox', { name: 'Shirt i1' })).toBeChecked()
    expect(screen.getByRole('checkbox', { name: 'Shirt i2' })).toBeChecked()
    for (const name of actions) expect(names().filter((label) => label === name)).toHaveLength(1)
    expect(screen.queryByRole('button', { name: 'Filter' })).not.toBeInTheDocument()

    fireEvent.click(button('Done selecting'))
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
    expect(button('Filter')).toBeInTheDocument()
  })

  it('selects all matching with the group in the filters', async () => {
    stored = Array.from({ length: 31 }, (_, index) => item(`p${index}`))
    at('group=tops')
    vi.mocked(api.post).mockResolvedValue({ queued: 31, skipped: 0, cooldown: 0, failed: 0, errors: [] })
    open()
    await screen.findByText('Shirt p0')
    await menu('Select')

    fireEvent.click(screen.getByRole('button', { name: 'Select all' }))
    fireEvent.click(button('Select all 31 matching'))
    fireEvent.click(button('Re-analyze'))

    await waitFor(() => expect(api.post).toHaveBeenCalled())
    expect(vi.mocked(api.post).mock.calls[0][1]).toMatchObject({ select_all: true, filters: { group: 'tops' } })
  })
})

describe('a delete that is running or half done', () => {
  const batch = { deleted: 200, failed: 0, errors: [], has_more: true, next_cursor: 'c' }

  it.each([
    ['another refusal', new ApiError('gone', 500, undefined)],
    ['nothing left to delete', new ApiError('changed', 409, { detail: { error_code: 'SELECTION_CHANGED', count: 0 } })],
  ])('says how many were deleted before %s', async (_, refusal) => {
    stored = Array.from({ length: 31 }, (_, index) => item(`p${index}`))
    vi.mocked(api.post).mockReset()
    vi.mocked(api.post).mockResolvedValueOnce(batch).mockRejectedValueOnce(refusal)
    open()
    await screen.findByText('Shirt p0')
    await menu('Select')
    fireEvent.click(button('Select all'))
    fireEvent.click(button('Select all 31 matching'))
    fireEvent.click(button('Delete'))

    fireEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Delete' }))

    await waitFor(() => expect(toast.info).toHaveBeenCalledWith('200 items deleted. The rest were not.'))
    expect(toast.info).not.toHaveBeenCalledWith('Nothing was deleted.')
    expect(toast.error).not.toHaveBeenCalled()
  })

  it('keeps the selection through a group tab, select all and Re-analyze', async () => {
    stored = [item('i1'), item('i2'), item('i3')]
    let finish: (value: unknown) => void = () => {}
    vi.mocked(api.post).mockReset()
    vi.mocked(api.post).mockReturnValue(new Promise((resolve) => { finish = resolve }))
    open()
    await screen.findByText('Shirt i1')
    await menu('Select')
    fireEvent.click(screen.getByRole('checkbox', { name: 'Shirt i1' }))
    fireEvent.click(button('Delete'))
    fireEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(screen.queryByText('Shirt i1')).not.toBeInTheDocument())

    expect(button('Re-analyze')).toBeDisabled()
    expect(button('Rotate left')).toBeDisabled()
    expect(button('Remove background')).toBeDisabled()
    fireEvent.click(button('Select all'))
    expect(screen.getByText('1 selected')).toBeInTheDocument()
    fireEvent.click(button('Tops'))
    await waitFor(() => expect(asked().group).toBe('tops'))
    expect(screen.getByText('1 selected')).toBeInTheDocument()

    // The selection belonged to the view left behind, so it goes once the delete is over.
    await act(async () => finish({ deleted: 1, failed: 0, errors: [] }))
    await waitFor(() => expect(screen.queryByText('1 selected')).not.toBeInTheDocument())
  })
})

describe('the state of a piece', () => {
  it.each<[string, Partial<Item>, string[]]>([
    ['needing a wash', { needs_wash: true }, ['Needs wash']],
    ['a favorite', { favorite: true }, ['Favorite']],
    ['with copies', { quantity: 3, clean_count: 2 }, ['2 of 3 clean']],
    ['waiting for analysis', { status: 'processing' }, ['Queued', 'Cancel']],
    ['failed analysis', { status: 'error', ai_error: 'timed out' }, ['Analysis Failed', 'timed out', 'Retry', 'Dismiss']],
    ['failed rotation', { status: 'error', processing_kind: 'rotate' }, ['Rotation failed', 'Dismiss']],
  ])('says so for %s', async (_, extra, lines) => {
    stored = [item('i1', extra)]
    open()
    const tile = (await screen.findByText('Shirt i1')).closest('li') as HTMLElement

    for (const line of lines) expect(within(tile).getByText(line)).toBeInTheDocument()
    if (extra.processing_kind === 'rotate') {
      expect(within(tile).queryByText('Retry')).not.toBeInTheDocument()
    }
  })

  it('hides a dismissed failure', async () => {
    stored = [item('i1', { status: 'error' })]
    open()
    await screen.findByText('Analysis Failed')

    fireEvent.click(button('Dismiss'))

    expect(screen.queryByText('Analysis Failed')).not.toBeInTheDocument()
  })

  it('marks an archived piece and restores from its caption', async () => {
    at('archived=true')
    stored = [item('i1', { is_archived: true })]
    open()
    const tile = (await screen.findByText('Shirt i1')).closest('li') as HTMLElement

    expect(within(tile).getByText('Archived')).toBeInTheDocument()
    expect(within(tile).getByRole('button', { name: 'Restore Shirt i1' })).toBeInTheDocument()
  })
})
