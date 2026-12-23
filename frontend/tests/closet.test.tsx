import { readdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import WardrobePage from '@/app/dashboard/wardrobe/page'
import { api } from '@/lib/api'
import type { Item } from '@/lib/types'
import { emptyApiGet } from './api-mocks'

const address = vi.hoisted(() => ({ query: '' }))
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn(), back: vi.fn() }),
  usePathname: () => '/dashboard/wardrobe',
  useSearchParams: () => new URLSearchParams(address.query),
}))
vi.mock('@/lib/hooks/use-features', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/hooks/use-features')>()),
  useFeatures: () => ({ data: { photo_redraw: true } }),
}))
vi.unmock('next-intl')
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
  address.query = ''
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

function open() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <NextIntlClientProvider locale="en" messages={messages} onError={() => {}}>
        <WardrobePage />
      </NextIntlClientProvider>
    </QueryClientProvider>,
  )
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

    fireEvent.click(button('Close search'))
    expect(screen.queryByRole('searchbox')).not.toBeInTheDocument()
  })

  it('opens the search box for the top bar link', async () => {
    address.query = 'find=1'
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
    address.query = query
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

  it.each([
    ['Back returns to the place', true],
    ['a link starts at the top', false],
  ])('loads the next page; then %s', async (_, back) => {
    stored = Array.from({ length: 31 }, (_, index) => item(`p${index}`))
    const first = open()
    await screen.findByText('Shirt p0')
    expect(screen.queryByText('Shirt p30')).not.toBeInTheDocument()

    fireEvent.click(button('Show more'))
    await screen.findByText('Shirt p30')
    Object.defineProperty(window, 'scrollY', { configurable: true, value: 1200 })
    fireEvent.scroll(window)
    first.unmount()
    Object.defineProperty(window, 'scrollY', { configurable: true, value: 0 })

    listed = []
    if (back) {
      window.history.pushState(null, '', '/dashboard/wardrobe')
      window.dispatchEvent(new PopStateEvent('popstate'))
    }
    open()
    await screen.findByText('Shirt p0')

    if (back) {
      await screen.findByText('Shirt p30')
      await waitFor(() => expect(window.scrollTo).toHaveBeenCalledWith(0, 1200))
    } else {
      expect(screen.queryByText('Shirt p30')).not.toBeInTheDocument()
      expect(window.scrollTo).not.toHaveBeenCalled()
    }
  })

  it('starts at the top with one page when the view differs', async () => {
    window.sessionStorage.setItem('closet-place', JSON.stringify({ view: 'another', pages: 3, top: 900 }))
    open()
    await screen.findByText('Shirt i1')

    expect(listed.map((params) => params.page)).toEqual(['1'])
    expect(window.scrollTo).not.toHaveBeenCalled()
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
    address.query = 'group=shoes'
    open()
    await screen.findByText('Nothing in this group.')

    fireEvent.click(button('Show all'))

    expect(button('All')).toHaveAttribute('aria-pressed', 'true')
  })

  it('opens the piece a link names', async () => {
    address.query = 'item=i2'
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
    address.query = 'group=tops'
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
    address.query = 'archived=true'
    stored = [item('i1', { is_archived: true })]
    open()
    const tile = (await screen.findByText('Shirt i1')).closest('li') as HTMLElement

    expect(within(tile).getByText('Archived')).toBeInTheDocument()
    expect(within(tile).getByRole('button', { name: 'Restore Shirt i1' })).toBeInTheDocument()
  })
})
