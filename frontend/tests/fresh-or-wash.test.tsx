import { QueryClientProvider, type QueryClient } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DashboardLayout from '@/app/dashboard/layout'
import OutfitPage from '@/app/dashboard/outfits/[id]/page'
import BuildPage from '@/app/dashboard/outfits/new/page'
import OutfitsPage from '@/app/dashboard/outfits/page'
import SelfiePage from '@/app/dashboard/selfie/page'
import SuggestPage from '@/app/dashboard/suggest/page'
import { FreshOrWash } from '@/components/look/fresh-or-wash'
import { Today } from '@/components/look/today'
import { queryKeys } from '@/lib/hooks/query-keys'
import { useLoggedWear, type LoggedWear } from '@/lib/hooks/use-logged-wear'
import { LightboxProvider } from '@/lib/lightbox-context'
import { createQueryClient } from '@/lib/query-client'
import { sessionMock } from './setup'

const TODAY = '2026-12-22'
const PAST = '2026-12-10'

type Piece = { id: string; name: string; type: string; needs_wash: boolean; last_worn_at?: string; last_washed_at?: string; quantity?: number; clean_count?: number }
type Wear = { wear_id: string; local_date: string; outfit: { id: string; name: string; occasion: string; items: Piece[] } }
const server = vi.hoisted(() => ({
  closet: [] as unknown[], modes: {} as Record<string, string>, wears: [] as unknown[], open: true, undone: false, refuseWash: false,
  // The outfit that a wear lands on, where it is another than the one tapped.
  landsOn: 'look', params: '', path: '/dashboard', outfitId: 'look', saved: [] as unknown[],
  // Keeps the reads of single items waiting.
  itemRead: null as Promise<void> | null, push: vi.fn(), get: vi.fn(), post: vi.fn(),
}))
const closet = () => server.closet as Piece[]
const wears = () => server.wears as Wear[]
const look = (id = 'look') => ({
  id, name: 'Look', occasion: 'casual', status: 'pending', source: 'manual', scheduled_for: null, saved_at: '2026-01-01',
  feedback: null, items: closet(),
})
const logs = (day: string) => {
  const outfit = look(server.landsOn)
  const wearId = server.undone ? 'wear-2' : 'wear-1'
  server.wears = [{ wear_id: wearId, local_date: day, outfit }]
  server.closet = closet().map((piece) => ({ ...piece, last_worn_at: [piece.last_worn_at ?? '', day].sort().at(-1) }))
  server.open = false
  return { ...outfit, wear_id: wearId, feedback: { rating: null, worn_at: day } }
}

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: server.push, replace: vi.fn(), back: vi.fn() }),
  usePathname: () => server.path,
  useSearchParams: () => new URLSearchParams(server.params),
  useParams: () => ({ id: server.outfitId }),
}))
vi.mock('@/lib/hooks/use-auth', () => ({ useAuth: () => ({ user: { onboarding_completed: true }, isAuthenticated: true, isLoading: false, error: null }) }))
vi.mock('@/components/top-nav', () => ({ TopNav: () => null }))
vi.mock('@/components/phone-nav', () => ({ PhoneNav: () => null }))
vi.mock('@/components/upload-queue-indicator', () => ({ UploadQueueIndicator: () => null }))
vi.mock('next/image', () => ({ default: () => null }))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof import('@/lib/api')>()),
  api: { get: server.get, post: server.post, patch: vi.fn() },
}))
vi.mock('@/lib/hooks/use-selfie', () => ({
  useSelfieRecognition: () => ({ mutate: (_file: File, { onSuccess }: { onSuccess: (result: unknown) => void }) => onSuccess({ matches: closet() }), reset: vi.fn(), isSuccess: true }),
  useConfirmSelfie: () => ({ mutate: (_body: unknown, { onSuccess }: { onSuccess: (saved: unknown) => void }) => onSuccess(logs(TODAY)), reset: vi.fn(), isSuccess: wears().length > 0 }),
}))

let client: QueryClient
const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
const asks = (name: string) => screen.findByRole('group', { name })
const choice = (group: HTMLElement, name: 'fresh' | 'needsWash') => within(group).getByRole('button', { name })
const washes = () => server.post.mock.calls.map(([path]) => path).filter((path) => path.endsWith('/in-the-wash'))
const settled = () => waitFor(() => expect(client.isFetching() + client.isMutating()).toBe(0))

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(`${TODAY}T12:00:00Z`))
  sessionMock.status = 'authenticated'
  client = createQueryClient()
  Object.assign(server, {
    closet: [
      { id: 'tee', name: 'Gray tee', type: 't-shirt', needs_wash: false },
      { id: 'jeans', name: 'Blue jeans', type: 'jeans', needs_wash: false },
    ],
    modes: { 't-shirt': 'manual', jeans: 'count' }, wears: [], open: true, undone: false, refuseWash: false, landsOn: 'look', params: '', path: '/dashboard', outfitId: 'look', saved: [], itemRead: null,
  })
  window.scrollTo = vi.fn()
  window.sessionStorage.clear()
  window.localStorage.clear()
  window.history.replaceState({}, '', '/dashboard')
  URL.createObjectURL = vi.fn(() => 'blob:me')
  URL.revokeObjectURL = vi.fn()
  server.push.mockReset()
  server.get.mockReset().mockImplementation(async (path: string, options?: { params?: Record<string, string> }) => {
    const { ApiError } = await import('@/lib/api')
    if (path === '/users/me') return { timezone: 'UTC' }
    if (path === '/users/me/preferences') return { default_occasion: 'casual', laundry_modes: server.modes }
    if (path === '/wears') {
      const { date_from: from = '', date_to: to = '9999' } = options?.params ?? {}
      return { wears: options?.params?.before ? [] : wears().filter((wear) => wear.local_date >= from && wear.local_date <= to), has_more: false }
    }
    if (path === '/suggestions') {
      return server.open && options?.params?.date === TODAY
        ? [{ id: 's-1', status: 'suggested', origin: 'on_demand', outfit_id: 'look', outfit: look(), outfit_rating: null, proposed_items: closet().map(({ id }) => ({ item_id: id })) }] : []
    }
    if (path === '/outfit-records') return { outfits: [{ ...look(), pieces: closet(), rating: null, wears: [] }], total: 1, page: 1, has_more: false }
    if (path === '/outfits') return { outfits: server.saved, total: server.saved.length, has_more: false }
    if (path === `/outfits/${server.outfitId}`) return look(server.outfitId)
    if (path === '/items') return { items: closet().map((piece) => ({ ...piece, status: 'ready', is_archived: false })), total: 2, page: 1, has_more: false }
    if (path === '/items/types') return []
    const piece = closet().find(({ id }) => path === `/items/${id}`)
    if (piece) { await server.itemRead; return { ...piece } }
    throw new ApiError('Unknown', 404, {})
  })
  server.post.mockReset().mockImplementation(async (path: string, body?: { date?: string; scheduled_for?: string; mark_worn?: boolean }) => {
    const { ApiError } = await import('@/lib/api')
    if (path === '/suggestions/s-1/wear') { logs(TODAY); return { outfit_id: server.landsOn, wear_id: 'wear-1', already_logged: false } }
    if (path.endsWith('/wore')) return logs(body!.date!)
    if (path.endsWith('/wear-today')) return { ...logs(body!.scheduled_for!), already_logged: false }
    if (path === '/outfits/studio') return body!.mark_worn ? logs(body!.scheduled_for!) : look()
    if (path === '/outfits/suggest-name') return { name: null, source: 'plain' }
    if (path === '/wears/wear-1/undo') { server.wears = []; server.undone = true; return { ...look(), learning_stale: false } }
    if (path.endsWith('/in-the-wash')) {
      if (server.refuseWash) throw new ApiError('Down', 500, {})
      server.closet = closet().map((piece) => (path === `/items/${piece.id}/in-the-wash` ? { ...piece, needs_wash: true } : piece))
      return {}
    }
    throw new ApiError('Unknown', 404, {})
  })
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  sessionMock.status = 'unauthenticated'
  sessionMock.data = null
})

describe('the question', () => {
  const ask = (day = TODAY, wear: LoggedWear = { wearId: 'wear-1', day }) => {
    logs(day)
    return render(<FreshOrWash wear={wear} />, { wrapper })
  }

  it('lists only the pieces of a type set to I\'ll mark it, as Fresh, and changes nothing by itself', async () => {
    ask()
    const tee = await asks('Gray tee')
    expect(choice(tee, 'fresh')).toHaveAttribute('aria-pressed', 'true')
    expect(choice(tee, 'needsWash')).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(choice(tee, 'fresh'))
    await settled()
    expect(screen.queryByRole('group', { name: 'Blue jeans' })).toBeNull()
    expect(server.post).not.toHaveBeenCalled()
  })

  it('puts the piece in the wash once and keeps its row', async () => {
    ask()
    const tee = await asks('Gray tee')
    fireEvent.click(choice(tee, 'needsWash'))
    fireEvent.click(choice(tee, 'needsWash'))
    await waitFor(() => expect(closet()[0].needs_wash).toBe(true))
    await settled()
    expect(washes()).toEqual(['/items/tee/in-the-wash'])
    expect(choice(await asks('Gray tee'), 'needsWash')).toHaveAttribute('aria-pressed', 'true')
    expect(choice(await asks('Gray tee'), 'fresh')).toBeDisabled()
  })

  it('goes back to Fresh when it could not be saved', async () => {
    server.refuseWash = true
    ask()
    fireEvent.click(choice(await asks('Gray tee'), 'needsWash'))
    await waitFor(() => expect(washes()).toHaveLength(1))
    await settled()
    expect(choice(await asks('Gray tee'), 'fresh')).toHaveAttribute('aria-pressed', 'true')
    expect(choice(await asks('Gray tee'), 'needsWash')).toBeEnabled()
  })

  it.each([
    ['no type is set to I\'ll mark it', () => { server.modes = { 't-shirt': 'count' } }],
    ['no laundry mode was ever chosen', () => { server.modes = {} }],
    ['the piece is in the wash already', () => { server.closet = closet().map((piece) => ({ ...piece, needs_wash: true })) }],
    ['one of its copies is in the wash already', () => { server.closet = [{ ...closet()[0], quantity: 3, clean_count: 2 }] }],
    ['the piece never needs washing', () => { server.closet = [{ id: 'specs', name: 'Specs', type: 'glasses', needs_wash: false }]; server.modes = { glasses: 'manual' } }],
  ])('shows nothing when %s', async (_name, arrange) => {
    arrange()
    const { container } = ask()
    await settled()
    expect(server.get).toHaveBeenCalledWith('/users/me/preferences')
    expect(container).toBeEmptyDOMElement()
  })

  it.each([
    ['washed since', { last_washed_at: '2026-12-11' }, false],
    ['worn since', { last_worn_at: TODAY }, false],
    ['neither washed nor worn since', { last_washed_at: PAST, last_worn_at: '2026-12-01' }, true],
  ])('for a past day, asks about a piece %s: %s', async (_name, dates, asked) => {
    server.closet = [{ ...closet()[0], ...dates }]
    // Read before the wear, so the cached item knows nothing of it.
    client.setQueryData(queryKeys.item('tee'), { id: 'tee', name: 'Gray tee', type: 't-shirt', needs_wash: false })
    let answer = () => {}
    server.itemRead = new Promise<void>((resolve) => { answer = resolve })
    ask(PAST)
    await waitFor(() => expect(server.get).toHaveBeenCalledWith('/items/tee'))
    expect(screen.queryByRole('group')).toBeNull()
    await act(async () => answer())
    await settled()
    expect(screen.queryAllByRole('group', { name: 'Gray tee' })).toHaveLength(asked ? 1 : 0)
  })
})

describe('where a wear is logged', () => {
  const press = async (name: string) => {
    await waitFor(() => expect(screen.getAllByRole('button', { name })[0]).toBeEnabled())
    await act(async () => { fireEvent.click(screen.getAllByRole('button', { name })[0]) })
  }

  it('asks on Today until the wear is undone, and keeps a piece in the wash', async () => {
    render(<Today />, { wrapper })
    await screen.findByRole('heading', { name: 'Look' })
    expect(screen.queryByRole('group', { name: 'Gray tee' })).toBeNull()
    await press('wear')
    fireEvent.click(choice(await asks('Gray tee'), 'needsWash'))
    await waitFor(() => expect(closet()[0].needs_wash).toBe(true))
    await settled()
    await press('undo')
    await waitFor(() => expect(screen.queryByRole('group', { name: 'Gray tee' })).toBeNull())
    expect(closet()[0].needs_wash).toBe(true)
  })

  it.each([
    ['Today', () => <Today />, 'wear'],
    ['Suggest Outfit', () => <SuggestPage />, 'wore'],
  ])('takes the rows away on %s as soon as Undo is tapped, and brings them back if it fails', async (_name, page, wearButton) => {
    render(page(), { wrapper })
    await press(wearButton)
    await asks('Gray tee')
    await settled()
    let refuse = (_error: Error) => {}
    server.post.mockImplementationOnce(() => new Promise((_resolve, reject) => { refuse = reject }))
    await press('undo')
    expect(screen.queryByRole('group', { name: 'Gray tee' })).toBeNull()
    await act(async () => refuse(new Error('offline')))
    expect(await asks('Gray tee')).toBeInTheDocument()
  })

  it('leaves the rows away while the wears are read again after Undo', async () => {
    render(<Today />, { wrapper })
    await press('wear')
    await asks('Gray tee')
    await settled()
    const get = server.get.getMockImplementation()!
    server.get.mockImplementation((path: string, options?: unknown) => (path === '/wears' ? new Promise(() => {}) : get(path, options)))
    await press('undo')
    await waitFor(() => expect(client.isMutating()).toBe(0))
    expect(screen.queryByRole('group', { name: 'Gray tee' })).toBeNull()
  })

  it('has the rows right after the picture for the Tab key on Today', async () => {
    render(<Today />, { wrapper })
    await press('wear')
    const rows = (await asks('Gray tee')).closest('section')!
    expect(screen.getByLabelText('outfit').nextElementSibling).toBe(rows)
  })

  it('keeps the rows of the day on screen when the wear of another day is answered late', async () => {
    window.history.replaceState({}, '', `/dashboard/suggest?date=${PAST}`)
    render(<SuggestPage />, { wrapper })
    const post = server.post.getMockImplementation()!
    let answer = () => {}
    server.post.mockImplementationOnce(() => new Promise((resolve) => {
      answer = () => resolve({ id: 'look', wear_id: 'wear-past' })
    }))
    await press('wore')
    server.post.mockImplementation(post)
    await press('showToday')
    await press('wore')
    await asks('Gray tee')
    await act(async () => answer())
    await act(async () => {})
    expect(screen.getByRole('group', { name: 'Gray tee' })).toBeInTheDocument()
  })

  it('does not ask on Today about a wear that was not logged here', async () => {
    logs(TODAY)
    render(<Today />, { wrapper })
    await screen.findByRole('heading', { name: 'Look' })
    await settled()
    expect(screen.queryByRole('group', { name: 'Gray tee' })).toBeNull()
  })

  it.each([['today', TODAY], ['a past day', PAST]])('asks on Suggest Outfit for %s', async (_name, day) => {
    window.history.replaceState({}, '', `/dashboard/suggest?date=${day}`)
    server.params = `date=${day}`
    render(<SuggestPage />, { wrapper })
    await press('wore')
    expect(await asks('Gray tee')).toBeInTheDocument()
    expect(wears()[0].local_date).toBe(day)
  })

  it('asks on the outfit page', async () => {
    render(<OutfitPage />, { wrapper })
    await press('detail.wearToday')
    expect(await asks('Gray tee')).toBeInTheDocument()
  })

  it.each([
    ['a new wear', { wear_id: 'wear-1', already_logged: false }, { wearId: 'wear-1', day: TODAY }],
    ['a wear that was already logged', { wear_id: 'wear-1', already_logged: true }, null],
    ['a reply without a wear', { wear_id: null }, null],
  ])('takes up %s as it should', (_name, reply, expected) => {
    const { result } = renderHook(() => useLoggedWear('/dashboard'))
    act(() => result.current.logged(reply, TODAY))
    expect(result.current.wear).toEqual(expected)
  })

  it('asks on the next page when the wear opens another outfit, and only there', async () => {
    server.landsOn = 'other'
    const first = render(<OutfitPage />, { wrapper })
    await press('detail.wearToday')
    expect(server.push).toHaveBeenCalledWith('/dashboard/outfits/other')
    await settled()
    expect(screen.queryByRole('group', { name: 'Gray tee' })).toBeNull()
    first.unmount()
    server.outfitId = 'other'
    const second = render(<OutfitPage />, { wrapper })
    expect(await asks('Gray tee')).toBeInTheDocument()
    second.unmount()
    render(<OutfitPage />, { wrapper })
    await screen.findByRole('button', { name: 'detail.wearToday' })
    await settled()
    expect(screen.queryByRole('group', { name: 'Gray tee' })).toBeNull()
  })

  it.each([['today', ''], ['a past day', PAST]])('asks on Outfits after a new outfit was worn on %s', async (_name, day) => {
    sessionMock.data = { user: { id: 'me' }, expires: '' } as typeof sessionMock.data
    window.localStorage.setItem('studio_draft_v2:me', JSON.stringify({ items: ['tee', 'jeans'], name: 'Mine', occasion: 'casual', timestamp: Date.now() }))
    const build = render(<LightboxProvider><BuildPage /></LightboxProvider>, { wrapper })
    await press('save')
    const sheet = within(await screen.findByRole('dialog'))
    fireEvent.click(sheet.getByRole('checkbox'))
    if (day) fireEvent.change(sheet.getByLabelText('day'), { target: { value: day } })
    await waitFor(() => expect(sheet.getByRole('button', { name: 'save' })).toBeEnabled())
    fireEvent.click(sheet.getByRole('button', { name: 'save' }))
    await waitFor(() => expect(server.push).toHaveBeenCalledWith('/dashboard/outfits?filter=worn'))
    build.unmount()
    render(<OutfitsPage />, { wrapper })
    expect(await asks('Gray tee')).toBeInTheDocument()
    expect(wears()[0].local_date).toBe(day || TODAY)
  })

  it.each([
    ['another page that logs wears', '/dashboard', () => <Today />],
    ['a page that logs none', '/dashboard/more', () => <p>More</p>],
  ])('drops a wear handed to Outfits when Back leads to %s', async (_name, path, page) => {
    const at = (address: string, shown: ReactNode) => { server.path = address; return <DashboardLayout>{shown}</DashboardLayout> }
    logs(TODAY)
    const { result } = renderHook(() => useLoggedWear('/dashboard/outfits/new'))
    const view = render(at('/dashboard/outfits/new', <p>Build</p>), { wrapper })
    act(() => result.current.logged({ wear_id: 'wear-1' }, TODAY, '/dashboard/outfits'))
    view.rerender(at(path, page()))
    await settled()
    if (path === '/dashboard') await screen.findByRole('heading', { name: 'Look' })
    await settled()
    expect(screen.queryByRole('group', { name: 'Gray tee' })).toBeNull()
    view.rerender(at('/dashboard/outfits', <OutfitsPage />))
    const later = renderHook(() => useLoggedWear('/dashboard/outfits'))
    expect(later.result.current.wear).toBeNull()
    await settled()
    expect(screen.queryByRole('group', { name: 'Gray tee' })).toBeNull()
  })

  it('keeps a wear handed to Outfits through the change of page', async () => {
    const at = (address: string, shown: ReactNode) => { server.path = address; return <DashboardLayout>{shown}</DashboardLayout> }
    logs(TODAY)
    const { result } = renderHook(() => useLoggedWear('/dashboard/outfits/new'))
    const view = render(at('/dashboard/outfits/new', <p>Build</p>), { wrapper })
    act(() => result.current.logged({ wear_id: 'wear-1' }, TODAY, '/dashboard/outfits'))
    view.rerender(at('/dashboard/outfits', <p>Loading</p>))
    view.rerender(at('/dashboard/outfits', <OutfitsPage />))
    expect(await asks('Gray tee')).toBeInTheDocument()
  })

  it('asks again after Replace on Suggest Outfit', async () => {
    logs(TODAY)
    server.saved = [{ ...look('saved'), name: 'Saved' }]
    render(<SuggestPage />, { wrapper })
    await press('replace')
    await press('Saved')
    expect(await asks('Gray tee')).toBeInTheDocument()
    expect(server.post.mock.calls.map(([path]) => path)).toEqual(['/wears/wear-1/undo', '/outfits/saved/wore'])
  })

  it('asks after Outfit selfie', async () => {
    render(<SelfiePage />, { wrapper })
    fireEvent.change(screen.getByLabelText('choosePhoto'), { target: { files: [new File(['me'], 'me.jpg', { type: 'image/jpeg' })] } })
    await press('confirm')
    expect(await asks('Gray tee')).toBeInTheDocument()
  })
})
