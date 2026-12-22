import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { OutfitCountingSettings } from '@/components/outfit-regroup'
import { api, ApiError } from '@/lib/api'
import { createQueryClient } from '@/lib/query-client'
import { queryKeys } from '@/lib/hooks/query-keys'

vi.mock('@/lib/api', () => ({
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn() },
  setAccessToken: vi.fn(),
  NetworkError: class extends Error {},
  ApiError: class extends Error {
    constructor(message: string, public status: number, public data: unknown) {
      super(message)
    }
  },
}))
vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }))
vi.mock('@/lib/hooks/use-items', () => ({
  useItemTypes: () => ({
    data: [{ type: 'socks' }, { type: 'hat' }, { type: 'shirt' }],
    isLoading: false,
    isError: false,
  }),
}))
vi.mock('next/image', () => ({ default: ({ fill, ...props }: any) => <img {...props} /> }))

const row = { occasion: 'casual', rating: null, never_at: null }
const combined = {
  ...row,
  outfit_id: 'o1',
  item_ids: ['i1'],
  made_of: [
    { id: 'o1', name: 'Work look', item_ids: ['i1'] },
    { id: 'o2', name: 'Friday look', item_ids: ['i2'] },
  ],
  wears_moved_in: [],
}
const split = {
  ...row,
  outfit_id: null,
  item_ids: ['i3'],
  made_of: [],
  wears_moved_in: [{ from_outfit_id: 'o3', wear_ids: ['w1'] }],
}
const twoSourcesOneNew = {
  ...row,
  outfit_id: null,
  item_ids: ['i4'],
  made_of: [],
  wears_moved_in: [
    { from_outfit_id: 'o3', wear_ids: ['w1'] },
    { from_outfit_id: 'unnamed', wear_ids: ['w2'] },
  ],
}
const holderPlusMoved = {
  ...row,
  outfit_id: 'o1',
  item_ids: ['i1'],
  made_of: [{ id: 'o1', name: 'Work look', item_ids: ['i1'] }],
  wears_moved_in: [{ from_outfit_id: 'unnamed', wear_ids: ['w2'] }],
}
const outfits: Record<string, unknown> = {
  o3: { id: 'o3', name: 'Gym look', items: [{ id: 'i9' }] },
  unnamed: { id: 'unnamed', name: null, items: [{ id: 'i5' }] },
}

async function lookUp(path: string) {
  const [, kind, id] = path.split('/')
  if (kind === 'outfits') return outfits[id]
  return { id, type: 'shirt', name: `piece ${id}`, thumbnail_url: `/${id}.webp` }
}

const nothingLost = {
  ratings: [], notes: [], never_marks: [], family_ratings: [], same_day_wears: [],
  gained_ratings: [], gained_never_marks: [],
}
const report = {
  token: 'token-1',
  results: [combined, split],
  lost: {
    ratings: [{}], notes: [{}], never_marks: ['o2'], family_ratings: [{}],
    gained_ratings: [], gained_never_marks: [] as string[],
    same_day_wears: [{ outfit_id: 'o1', item_ids: ['i1'], date: '2026-03-04' }],
  },
}

let client: QueryClient

function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

const preferences = vi.fn(async () => ({ outfit_identity_types: {} as Record<string, boolean> }))

function Harness() {
  const { data } = useQuery({ queryKey: queryKeys.preferences, queryFn: preferences })
  return (
    <OutfitCountingSettings
      saved={data?.outfit_identity_types ?? {}}
      values={{}}
      defaults={{ socks: 1, hat: 1, shirt: 1 }}
      modes={{}}
      onChange={vi.fn()}
      onModeChange={vi.fn()}
    />
  )
}

async function renderSettings(
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } }),
) {
  client = queryClient
  vi.spyOn(client, 'invalidateQueries')
  vi.mocked(api.get).mockImplementation(lookUp)
  render(<Harness />, { wrapper })
  await waitFor(() => expect(client.getQueryData(queryKeys.preferences)).toBeDefined())
  const [socks, hat, shirt] = screen.getAllByRole('switch')
  return { socks, hat, shirt }
}

async function tapApply() {
  const button = within(await screen.findByRole('dialog')).getByRole('button', { name: 'counting.apply' })
  await waitFor(() => expect(button).toBeEnabled())
  fireEvent.click(button)
}

function review() {
  fireEvent.click(screen.getByRole('button', { name: 'counting.review' }))
}

afterEach(() => {
  preferences.mockClear()
  vi.mocked(api.get).mockReset()
  vi.mocked(toast.success).mockReset()
  vi.mocked(api.post).mockReset()
  vi.mocked(api.patch).mockReset()
  vi.mocked(toast.error).mockReset()
})

describe('counting switches', () => {
  it('asks for one preview of every changed switch', async () => {
    vi.mocked(api.post).mockResolvedValue(report)
    const { socks, hat } = await renderSettings()
    fireEvent.click(socks)
    fireEvent.click(hat)
    expect(api.post).not.toHaveBeenCalled()

    review()
    await screen.findByRole('dialog')

    expect(api.post).toHaveBeenCalledTimes(1)
    expect(api.post).toHaveBeenCalledWith('/users/me/preferences/outfit-types/preview', {
      outfit_identity_types: { socks: true, hat: true },
    })
    expect(api.patch).not.toHaveBeenCalled()
  })

  it('names what switching back cannot restore, and cancelling changes nothing', async () => {
    vi.mocked(api.post).mockResolvedValue(report)
    const { socks } = await renderSettings()
    fireEvent.click(socks)
    review()
    const dialog = within(await screen.findByRole('dialog'))
    for (const kind of ['ratings', 'notes', 'never_marks', 'family_ratings', 'same_day_wears']) {
      expect(dialog.getByText(`counting.lost.${kind}`)).toBeInTheDocument()
    }

    fireEvent.click(dialog.getByRole('button', { name: 'counting.cancel' }))

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(api.post).toHaveBeenCalledTimes(1)
    expect(socks).not.toBeChecked()
  })

  it('applies the previewed change and lists combined and split outfits', async () => {
    vi.mocked(api.post).mockResolvedValue(report)
    const { socks } = await renderSettings()
    fireEvent.click(socks)
    review()
    await tapApply()

    const done = within(await screen.findByRole('dialog', { name: 'counting.done' }))
    expect(api.post).toHaveBeenLastCalledWith('/users/me/preferences/outfit-types/apply', {
      outfit_identity_types: { socks: true },
      token: 'token-1',
    })
    expect(done.getByText('counting.combined')).toBeInTheDocument()
    expect(done.getByText('Friday look')).toBeInTheDocument()
    expect(done.getByText('counting.split')).toBeInTheDocument()
    expect(done.getByText('Gym look')).toBeInTheDocument()
    expect(done.getByText('counting.sameDay')).toBeInTheDocument()
    expect(done.getByText(/Mar 4|3\/4/)).toBeInTheDocument()
    expect(done.getByRole('img', { name: 'piece i3' })).toBeInTheDocument()
  })

  it('asks before applying a regroup that loses nothing', async () => {
    vi.mocked(api.post).mockResolvedValue({ token: 't', results: [combined], lost: nothingLost })
    const { socks } = await renderSettings()
    fireEvent.click(socks)
    review()

    const dialog = within(await screen.findByRole('dialog', { name: 'counting.confirm' }))
    expect(dialog.getByText('counting.combined')).toBeInTheDocument()
    expect(dialog.queryByText('counting.cannotRestore')).not.toBeInTheDocument()
    expect(api.post).toHaveBeenCalledTimes(1)
  })

  it('applies a change that regroups nothing without a dialog', async () => {
    vi.mocked(api.post).mockResolvedValue({ token: 't', results: [], lost: nothingLost })
    const { socks } = await renderSettings()
    fireEvent.click(socks)
    review()

    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('counting.saved'))
    expect(api.post).toHaveBeenCalledTimes(2)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  async function applyFailingWith(error: unknown) {
    vi.mocked(api.post).mockResolvedValueOnce(report).mockRejectedValueOnce(error)
    const { socks } = await renderSettings()
    fireEvent.click(socks)
    review()
    await tapApply()
    await waitFor(() => expect(toast.error).toHaveBeenCalled())
    expect(socks).not.toBeChecked()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  }

  it.each([
    [409, 'REGROUP_BUSY', 'counting.busy'],
    [409, 'REGROUP_PLAN_CHANGED', 'counting.changed'],
    [422, undefined, 'counting.failed'],
  ])('says nothing changed when apply is refused with %s %s', async (status, code, message) => {
    await applyFailingWith(new ApiError('no', status, { detail: { error_code: code } }))

    expect(toast.error).toHaveBeenCalledWith(message)
  })

  it.each([
    ['a server error', new ApiError('no', 502, {})],
    ['no answer', new TypeError('Failed to fetch')],
  ])('fetches again and does not claim nothing changed after %s', async (_name, error) => {
    await applyFailingWith(error)

    expect(toast.error).toHaveBeenCalledWith('counting.unsure')
    for (const queryKey of [queryKeys.preferences, queryKeys.outfits.all, queryKeys.everyOutfit, queryKeys.analytics.all]) {
      expect(client.invalidateQueries).toHaveBeenCalledWith({ queryKey })
    }
  })

  it('says the preview could not load when it fails', async () => {
    vi.mocked(api.post).mockRejectedValueOnce(new TypeError('Failed to fetch'))
    const { socks } = await renderSettings()
    fireEvent.click(socks)
    review()

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('counting.previewFailed'))
    expect(socks).not.toBeChecked()
  })

  it('disables the switches while a preview runs', async () => {
    vi.mocked(api.post).mockReturnValue(new Promise(() => {}))
    const { socks, hat } = await renderSettings()
    fireEvent.click(socks)
    review()

    await waitFor(() => expect(hat).toBeDisabled())
    expect(socks).toBeDisabled()
  })

  it('disables the switches while an apply runs', async () => {
    vi.mocked(api.post).mockResolvedValueOnce(report).mockReturnValueOnce(new Promise(() => {}))
    const { socks, hat } = await renderSettings()
    fireEvent.click(socks)
    review()
    await tapApply()

    await waitFor(() => expect(hat).toBeDisabled())
  })

  it.each([
    ['two sources land on one new key', twoSourcesOneNew, ['i4', 'i5'], ['Gym look']],
    ['moved wears join one holder', holderPlusMoved, ['i1', 'i5'], ['Work look']],
  ])('draws the result and what it is made of when %s', async (_name, result, pieces, names) => {
    vi.mocked(api.post).mockResolvedValue({ token: 't', results: [result], lost: nothingLost })
    const { socks } = await renderSettings()
    fireEvent.click(socks)
    review()

    const dialog = within(await screen.findByRole('dialog'))
    for (const piece of pieces) {
      expect((await dialog.findAllByRole('img', { name: `piece ${piece}` })).length).toBeGreaterThan(0)
    }
    for (const name of names) expect(dialog.getByText(name)).toBeInTheDocument()
  })

  it('reports the sources as the preview showed them', async () => {
    const result = { ...report, results: [split] }
    vi.mocked(api.post).mockResolvedValue(result)
    const { socks } = await renderSettings()
    fireEvent.click(socks)
    review()
    await within(await screen.findByRole('dialog')).findByText('Gym look')
    // After the regroup the old ID answers with the outfit that survived.
    vi.mocked(api.get).mockImplementation(async (path: string) =>
      path === '/outfits/o3' ? { id: 'o9', name: 'Survivor', items: [] } : lookUp(path),
    )
    vi.mocked(api.get).mockClear()
    await tapApply()

    const done = within(await screen.findByRole('dialog', { name: 'counting.done' }))
    await client.invalidateQueries({ queryKey: ['outfit'] })
    expect(done.getByText('Gym look')).toBeInTheDocument()
    expect(done.queryByText('Survivor')).not.toBeInTheDocument()
    expect(api.get).not.toHaveBeenCalledWith('/outfits/o3')
  })

  it('shows only a blank tile for a lookup that fails', async () => {
    vi.mocked(api.post).mockResolvedValue(report)
    const { socks } = await renderSettings(createQueryClient())
    vi.mocked(api.get).mockRejectedValue(new ApiError('Item not found', 404, {}))
    fireEvent.click(socks)
    review()

    const dialog = within(await screen.findByRole('dialog'))
    await waitFor(() => expect(dialog.getByRole('button', { name: 'counting.apply' })).toBeEnabled())
    expect(toast.error).not.toHaveBeenCalled()
  })

  it('says which outfit will take a Never mark, and then that it did', async () => {
    vi.mocked(api.post).mockResolvedValue({
      ...report,
      results: [combined, split, { ...combined, outfit_id: 'o7' }],
      lost: { ...report.lost, gained_never_marks: ['o1'] },
    })
    const { socks } = await renderSettings()
    fireEvent.click(socks)
    review()

    const preview = within(await screen.findByRole('dialog'))
    const [marked, ...others] = preview.getAllByRole('listitem')
    expect(within(marked).getByText('counting.willBeNever')).toBeInTheDocument()
    for (const other of others) expect(within(other).queryByText('counting.willBeNever')).not.toBeInTheDocument()
    expect(preview.queryByText('counting.markedNever')).not.toBeInTheDocument()
    await tapApply()

    const done = within(await screen.findByRole('dialog', { name: 'counting.done' }))
    const [markedAfter, ...othersAfter] = done.getAllByRole('listitem')
    expect(within(markedAfter).getByText('counting.markedNever')).toBeInTheDocument()
    for (const other of othersAfter) expect(within(other).queryByText('counting.markedNever')).not.toBeInTheDocument()
    expect(done.queryByText('counting.willBeNever')).not.toBeInTheDocument()
  })

  it('offers Apply only once the pictures are there', async () => {
    vi.mocked(api.post).mockResolvedValue(report)
    const { socks } = await renderSettings()
    vi.mocked(api.get).mockImplementation(() => new Promise(() => {}))
    fireEvent.click(socks)
    review()

    const dialog = within(await screen.findByRole('dialog'))
    expect(dialog.getByRole('button', { name: 'counting.apply' })).toBeDisabled()
  })

  it.each([
    ['a saved', () => vi.mocked(api.post).mockResolvedValueOnce(report).mockResolvedValueOnce(report)],
    ['an unanswered', () => vi.mocked(api.post).mockResolvedValueOnce(report).mockRejectedValueOnce(new TypeError('gone'))],
  ])('keeps the switches locked until preferences come back after %s apply', async (_name, answer) => {
    answer()
    const { socks, hat } = await renderSettings()
    let arrive = () => {}
    preferences.mockImplementationOnce(
      () => new Promise((resolve) => { arrive = () => resolve({ outfit_identity_types: {} }) }),
    )
    fireEvent.click(socks)
    review()
    await tapApply()

    await waitFor(() => expect(preferences).toHaveBeenCalledTimes(2))
    expect(hat).toBeDisabled()
    arrive()
    await waitFor(() => expect(hat).toBeEnabled())
  })

  it('asks before the page is left while an apply runs', async () => {
    vi.mocked(api.post).mockResolvedValueOnce(report).mockReturnValueOnce(new Promise(() => {}))
    const { socks, hat } = await renderSettings()
    fireEvent.click(socks)
    review()
    expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(true)
    await tapApply()

    await waitFor(() => expect(hat).toBeDisabled())
    expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(false)
  })

  it('takes a switch flipped and flipped back as no change', async () => {
    const { hat } = await renderSettings()
    fireEvent.click(hat)
    expect(screen.getByRole('button', { name: 'counting.review' })).toBeInTheDocument()
    fireEvent.click(hat)

    expect(screen.queryByRole('button', { name: 'counting.review' })).not.toBeInTheDocument()
  })

  it('shows a type that always counts as on and fixed', async () => {
    const { shirt } = await renderSettings()
    expect(shirt).toBeChecked()
    expect(shirt).toBeDisabled()
    expect(screen.getByText('counting.fixed')).toBeInTheDocument()
  })
})
