import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { OutfitCountingSettings } from '@/components/outfit-regroup'
import { api, ApiError } from '@/lib/api'

vi.mock('@/lib/api', () => ({
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn() },
  setAccessToken: vi.fn(),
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
  useItem: (id: string) => ({ data: { id, type: 'shirt', name: `piece ${id}`, thumbnail_url: `/${id}.webp` } }),
}))
vi.mock('@/lib/hooks/use-outfits', () => ({
  useOutfit: (id: string) => ({ data: { id, name: 'Gym look', items: [] } }),
}))
vi.mock('next/image', () => ({ default: ({ fill, ...props }: any) => <img {...props} /> }))

const combined = {
  outfit_id: 'o1',
  item_ids: ['i1'],
  made_of: [
    { id: 'o1', name: 'Work look', item_ids: ['i1'] },
    { id: 'o2', name: 'Friday look', item_ids: ['i2'] },
  ],
  wears_moved_in: [],
}
const split = {
  outfit_id: null,
  item_ids: ['i3'],
  made_of: [],
  wears_moved_in: [{ from_outfit_id: 'o3', wear_ids: ['w1'] }],
}
const nothingLost = {
  ratings: [], notes: [], never_marks: [], family_ratings: [], same_day_wears: [],
}
const report = {
  token: 'token-1',
  results: [combined, split],
  lost: {
    ratings: [{}], notes: [{}], never_marks: ['o2'], family_ratings: [{}], same_day_wears: [{}],
  },
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

function renderSettings() {
  render(
    <OutfitCountingSettings
      saved={{}}
      values={{}}
      defaults={{ socks: 1, hat: 1, shirt: 1 }}
      modes={{}}
      onChange={vi.fn()}
      onModeChange={vi.fn()}
    />,
    { wrapper },
  )
  const [socks, hat, shirt] = screen.getAllByRole('switch')
  return { socks, hat, shirt }
}

function review() {
  fireEvent.click(screen.getByRole('button', { name: 'counting.review' }))
}

afterEach(() => {
  vi.mocked(api.post).mockReset()
  vi.mocked(api.patch).mockReset()
  vi.mocked(toast.error).mockReset()
})

describe('counting switches', () => {
  it('asks for one preview of every changed switch', async () => {
    vi.mocked(api.post).mockResolvedValue(report)
    const { socks, hat } = renderSettings()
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
    const { socks } = renderSettings()
    fireEvent.click(socks)
    review()
    const dialog = within(await screen.findByRole('dialog'))
    for (const kind of ['ratings', 'notes', 'never_marks', 'family_ratings', 'same_day_wears']) {
      expect(dialog.getByText(`counting.lost.${kind}`)).toBeInTheDocument()
    }

    fireEvent.click(dialog.getByRole('button', { name: 'counting.cancel' }))

    expect(api.post).toHaveBeenCalledTimes(1)
    expect(socks).not.toBeChecked()
  })

  it('applies the previewed change and lists combined and split outfits', async () => {
    vi.mocked(api.post).mockResolvedValue(report)
    const { socks } = renderSettings()
    fireEvent.click(socks)
    review()
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'counting.apply' }))

    const done = within(await screen.findByRole('dialog', { name: 'counting.done' }))
    expect(api.post).toHaveBeenLastCalledWith('/users/me/preferences/outfit-types/apply', {
      outfit_identity_types: { socks: true },
      token: 'token-1',
    })
    expect(done.getByText('counting.combined')).toBeInTheDocument()
    expect(done.getByText('Friday look')).toBeInTheDocument()
    expect(done.getByText('counting.split')).toBeInTheDocument()
    expect(done.getByText('Gym look')).toBeInTheDocument()
    expect(done.getByRole('img', { name: 'piece i3' })).toBeInTheDocument()
  })

  it('applies a change that regroups nothing without a dialog', async () => {
    vi.mocked(api.post).mockResolvedValue({ token: 't', results: [], lost: nothingLost })
    const { socks } = renderSettings()
    fireEvent.click(socks)
    review()

    await waitFor(() => expect(api.post).toHaveBeenCalledTimes(2))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it.each([
    ['REGROUP_BUSY', 'counting.busy'],
    ['REGROUP_PLAN_CHANGED', 'counting.changed'],
    [undefined, 'counting.failed'],
  ])('puts the switches back when apply answers %s', async (code, message) => {
    vi.mocked(api.post)
      .mockResolvedValueOnce(report)
      .mockRejectedValueOnce(new ApiError('no', 409, { detail: { error_code: code } }))
    const { socks } = renderSettings()
    fireEvent.click(socks)
    review()
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'counting.apply' }))

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(message))
    expect(socks).not.toBeChecked()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('shows a type that always counts as on and fixed', () => {
    const { shirt } = renderSettings()
    expect(shirt).toBeChecked()
    expect(shirt).toBeDisabled()
    expect(screen.getByText('counting.fixed')).toBeInTheDocument()
  })
})
