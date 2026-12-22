import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import SuggestPage from '@/app/dashboard/suggest/page'
import { api } from '@/lib/api'
import type { Outfit } from '@/lib/types'

const state = vi.hoisted(() => ({ profileReady: true, worn: false, openOn: '', open: [] as string[], pickerFilter: undefined as string | undefined }))
vi.mock('@/lib/api', async (original) => ({
  ...await original<typeof import('@/lib/api')>(),
  api: { get: vi.fn(), post: vi.fn() },
}))
vi.mock('@/lib/hooks/use-user', () => ({
  useUserToday: () => () => '2026-10-24',
  useUserProfile: () => ({ data: state.profileReady ? { timezone: 'America/New_York' } : undefined }),
}))
vi.mock('@/lib/hooks/use-weather', () => ({ useWeather: () => ({ data: undefined }) }))
vi.mock('@/lib/hooks/use-preferences', () => ({ usePreferences: () => ({ data: { default_occasion: 'casual' } }) }))
vi.mock('@/components/shared/item-picker', () => ({
  ItemPicker: ({ filterType }: { filterType?: string }) => { state.pickerFilter = filterType; return null },
}))
vi.mock('@/components/shared/occasion-chips', () => ({ OccasionChips: () => null }))
vi.mock('next/image', () => ({ default: () => null }))
const outfit = { id: 'suggestion', name: 'Look', occasion: 'casual', status: 'pending', source: 'on_demand', scheduled_for: '2026-10-24', items: [{ id: 'shirt', type: 'shirt', name: 'Shirt' }], feedback: null, suggestion_id: 'first' } as unknown as Outfit
const second = { ...outfit, id: 'second', name: 'Other look', suggestion_id: 'other' }
let queryClient: QueryClient
const wrapper = ({ children }: { children: React.ReactNode }) => <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>

// The day view above the form repeats the suggestion controls, so look only in the suggest column.
function column() {
  return screen.getByRole('heading', { level: 1 }).closest<HTMLElement>('.mx-auto')!
}

// Find one control before checking visibility instead of scanning every button's styles.
function button(name: string) {
  const control = ['next', 'previous'].includes(name)
    ? screen.getByLabelText(name, { selector: 'button' })
    : within(column()).getByText(name).closest('button')
  expect(control).toHaveRole('button')
  expect(control).toHaveAccessibleName(name)
  expect(control).toBeVisible()
  expect(control!.closest('[aria-hidden="true"]')).toBeNull()
  return control!
}

beforeEach(() => {
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  vi.clearAllMocks(); state.profileReady = true; state.worn = false; state.open = []; state.openOn = ''
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    if (path === '/suggestions') {
      if ((options as { params?: { date?: string } } | undefined)?.params?.date !== state.openOn) return []
      return state.open.map((id) => ({ id, outfit_id: 'record', status: 'suggested', occasion: 'casual', suggested_for: state.openOn, proposed_items: [{ item_id: 'shirt', layer_type: null, position: 0 }], outfit: { ...outfit, id: 'record' }, outfit_rating: null }))
    }
    if (path === '/wears') {
      const params = (options as { params?: { date_from?: string } }).params
      const wears = state.worn && params?.date_from ? [{ wear_id: 'wear', local_date: params.date_from, outfit: { ...outfit, id: 'record' } }] : []
      return { wears, total: wears.length, page: 1, has_more: false }
    }
    if (path === '/outfits/record') return { ...outfit, id: 'record' }
    if (path.startsWith('/outfit-records/')) return { rating: null }
    if (path === '/items/types') return [{ type: 'flats', count: 1 }, { type: 'shirt', count: 2 }, { type: 'underwear', count: 3 }]
    if (path === '/outfits/suggestion') return { ...outfit, feedback: state.worn ? { worn_at: '2026-10-24' } : null }
    return { outfits: [], items: [], total: 0, has_more: false }
  })
  vi.mocked(api.post).mockImplementation(async (path, body) => {
    if (path === '/outfits/suggest-options') {
      state.open = ['first', 'other']
      state.openOn = (body as { date: string }).date
      return [outfit, second].map((row) => ({ ...row, scheduled_for: state.openOn }))
    }
    if (path.endsWith('/wear')) { state.worn = true; state.open = []; return { outfit_id: 'record' } }
    return {}
  })
})
afterEach(() => {
  cleanup()
  queryClient.clear()
})

async function click(name: string) {
  await act(async () => { fireEvent.click(button(name)) })
}

async function generate() {
  await click('getSuggestion')
  button('notToday')
}

it('uses the shared selected date for generation and logging and disables tomorrow', async () => {
  render(<SuggestPage />, { wrapper })
  fireEvent.click(button('next'))
  await generate()
  expect(api.post).toHaveBeenCalledWith('/outfits/suggest-options', expect.objectContaining({ date: '2026-10-25' }))
  const wearButton = button('wore')
  expect(wearButton).toBeDisabled()
  fireEvent.click(wearButton)
  expect(vi.mocked(api.post).mock.calls.some(([path]) => path.endsWith('/wear'))).toBe(false)
  fireEvent.click(button('previous'))
  await generate()
  expect(api.post).toHaveBeenLastCalledWith('/outfits/suggest-options', expect.objectContaining({ date: '2026-10-24' }))
  await click('wore')
  button('getSuggestion')
  expect(api.post).toHaveBeenCalledWith('/suggestions/first/wear', undefined)
})

it('closes successful results before they can be dismissed, skipped or restarted', async () => {
  render(<SuggestPage />, { wrapper })
  await generate()
  await click('wore')
  button('getSuggestion')
  for (const name of ['notToday', 'never', 'save', 'startOver', 'options.generateNew']) {
    expect(within(column()).queryByRole('button', { hidden: true, name })).not.toBeInTheDocument()
  }
  expect(vi.mocked(api.post).mock.calls.filter(([path]) => /\/(accept|reject|skip)$/.test(path))).toEqual([])
})

it.each(['startOver', 'options.generateNew'])('never changes a wear already logged on the server via %s', async (action) => {
  render(<SuggestPage />, { wrapper })
  await generate()
  state.worn = true
  await click(action)
  // The server refuses to skip a worn suggestion, and the outfit is never skipped.
  if (action === 'options.generateNew') {
    expect(vi.mocked(api.post).mock.calls.filter(([path]) => path === '/outfits/suggest-options')).toHaveLength(2)
    button('notToday')
  } else {
    button('getSuggestion')
    expect(within(column()).queryByRole('button', { hidden: true, name: 'notToday' })).not.toBeInTheDocument()
  }
  expect(vi.mocked(api.post).mock.calls.filter(([path]) => /^\/outfits\/.*\/skip$/.test(path))).toEqual([])
})

it('keeps the note dialog open with an error when the dismissal is refused', async () => {
  render(<SuggestPage />, { wrapper })
  await generate()
  vi.mocked(api.post).mockRejectedValueOnce(new Error('Suggestion is already answered'))
  await click('notToday')
  const dialog = screen.getByRole('dialog')
  await act(async () => { fireEvent.click(within(dialog).getByRole('button', { name: 'notToday' })) })
  expect(within(dialog).getByRole('alert')).toHaveTextContent('failed')
})

it('resets notices and the swap dialog when switching options', async () => {
  render(<SuggestPage />, { wrapper })
  await generate()
  vi.mocked(api.post).mockRejectedValueOnce(new Error('Wear request failed'))
  await click('wore')
  expect(within(column()).getByRole('status')).toHaveTextContent('failed')
  const options = screen.getAllByText('options.optionNumber', { selector: 'button span' }).map((label) => {
    const control = label.closest('button')!
    expect(control).toHaveAccessibleName('options.optionNumber')
    expect(control).toHaveRole('button')
    expect(control).toBeVisible()
    expect(control.closest('[aria-hidden="true"]')).toBeNull()
    return control
  })
  fireEvent.click(button('swap'))
  expect(screen.getByRole('dialog')).toBeVisible()
  // Select the saved control while the dialog is open to exercise the option remount.
  fireEvent.click(options[1])
  expect.soft(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(within(column()).queryByText('failed')).not.toBeInTheDocument()
})

it('does not enable generation or result wear before profile loading completes', async () => {
  const { rerender } = render(<SuggestPage />, { wrapper })
  await generate()
  state.profileReady = false
  rerender(<SuggestPage />)
  const wearButton = button('wore')
  expect(wearButton).toBeDisabled()
  expect(button('next')).toBeDisabled()
  fireEvent.click(wearButton)
  expect(vi.mocked(api.post).mock.calls.some(([path]) => path.endsWith('/wear'))).toBe(false)
})

it('Suggest results have Not today, Never and Save and no Accept', async () => {
  render(<SuggestPage />, { wrapper })
  await generate()
  button('never')
  button('save')
  expect(screen.queryByRole('button', { hidden: true, name: /accept|loveIt|chooseThis/i })).not.toBeInTheDocument()
})

it('blocks the initial generation form until the profile resolves', () => {
  state.profileReady = false
  render(<SuggestPage />, { wrapper })
  const generateButton = button('getSuggestion')
  expect(generateButton).toBeDisabled()
  fireEvent.click(generateButton)
  expect(api.post).not.toHaveBeenCalled()
})

it('keeps the day view outside the narrow Suggest form', () => {
  render(<SuggestPage />, { wrapper })
  const dayView = screen.getByRole('heading', { name: 'title', level: 2 }).closest('section')!
  expect(dayView).not.toBeNull()
  expect(dayView.closest('.max-w-2xl')).toBeNull()
  const narrowForm = button('getSuggestion').closest('.max-w-2xl')!
  expect(narrowForm).not.toBeNull()
  expect(dayView.parentElement).toBe(narrowForm.parentElement)
})

it('offers each bottom type as a base item filter', async () => {
  render(<SuggestPage />, { wrapper })
  await act(async () => { fireEvent.click(screen.getByText('baseItem.chooseItem')) })
  const dialog = screen.getByRole('dialog')
  for (const bottom of ['pants', 'jeans', 'chinos', 'trousers', 'joggers', 'sweatpants']) {
    expect(within(dialog).getByRole('button', { name: bottom })).toBeVisible()
  }
})

it('gives an owned type outside the curated chips its own filter', async () => {
  render(<SuggestPage />, { wrapper })
  await act(async () => { fireEvent.click(screen.getByText('baseItem.chooseItem')) })
  const dialog = screen.getByRole('dialog')
  const flats = await within(dialog).findByRole('button', { name: 'flats' })
  expect(within(dialog).getAllByRole('button', { name: 'shirt' })).toHaveLength(1)
  expect(within(dialog).queryByRole('button', { name: 'underwear' })).toBeNull()
  expect(within(dialog).queryByRole('button', { name: 'heels' })).toBeNull()

  await act(async () => { fireEvent.click(flats) })
  expect(state.pickerFilter).toBe('flats')
})

it('passes over an open option on Try another even when its outfit was worn last month', async () => {
  const post = vi.mocked(api.post).getMockImplementation()!
  vi.mocked(api.post).mockImplementation(async (path, body) => {
    const result = await post(path, body)
    return path === '/outfits/suggest-options'
      ? (result as Outfit[]).map((row) => ({ ...row, feedback: { worn_at: '2026-09-20' } }))
      : result
  })
  render(<SuggestPage />, { wrapper })
  await generate()
  await click('options.generateNew')
  expect(api.post).toHaveBeenCalledWith('/suggestions/first/skip')
})
