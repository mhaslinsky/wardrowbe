import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ItemDetailDialog } from '@/components/item-detail-dialog'
import type { Item } from '@/lib/types'
import { api } from '@/lib/api'
import { emptyApiGet } from './api-mocks'

vi.unmock('next-intl')
vi.mock('@/lib/api', () => ({
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  setAccessToken: vi.fn(),
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))

beforeEach(() => {
  vi.mocked(api.get).mockImplementation(emptyApiGet)
})

function messages(locale: string, namespace: string) {
  return JSON.parse(
    readFileSync(resolve(__dirname, '..', 'messages', locale, `${namespace}.json`), 'utf8'),
  )
}

function wrapperFor(locale: string) {
  const all = Object.fromEntries(
    ['wardrobe', 'constants', 'common'].map((ns) => [ns, messages(locale, ns)]),
  )
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={client}>
        <NextIntlClientProvider locale={locale} messages={all} onError={() => {}}>
          {children}
        </NextIntlClientProvider>
      </QueryClientProvider>
    )
  }
}

const baseItem = {
  id: 'wash-item', type: 'shirt', status: 'ready', tags: {}, images: [],
  favorite: false, wear_count: 0, wears_since_wash: 0, effective_wash_interval: 2,
} as unknown as Item

function renderDialog(item: Item) {
  return render(<ItemDetailDialog item={item} open onOpenChange={() => {}} />, {
    wrapper: wrapperFor('en'),
  })
}

function startEditing() {
  fireEvent.click(screen.getByRole('button', { name: 'Edit item' }))
  return screen.getByRole('spinbutton', { name: /Wash Interval/ })
}

async function openEditor(item: Item) {
  const view = renderDialog(item)
  return { input: startEditing(), rerender: view.rerender }
}

// The save sends only changed fields, so this returns the PATCH body for the caller to check.
async function save(): Promise<Record<string, unknown>> {
  fireEvent.click(screen.getByRole('button', { name: 'Save' }))
  await waitFor(() => expect(api.patch).toHaveBeenCalled())
  const body = JSON.parse(JSON.stringify(vi.mocked(api.patch).mock.calls.at(-1)?.[1]))
  await waitFor(() => expect(screen.getByRole('button', { name: 'Edit item' })).toBeInTheDocument())
  vi.mocked(api.patch).mockClear()
  return body
}

function rename(value: string) {
  fireEvent.change(screen.getByPlaceholderText('Item name'), { target: { value } })
}

beforeEach(() => {
  vi.mocked(api.get).mockReset().mockResolvedValue([])
  vi.mocked(api.patch).mockReset().mockResolvedValue(baseItem)
})

describe('wash interval editing', () => {
  it('hides manual-mode wash progress and disables the override without clearing it', async () => {
    vi.mocked(api.get).mockImplementation(async (path) => (
      path === '/users/me/preferences' ? { laundry_modes: { shirt: 'manual' } } : []
    ) as never)
    renderDialog({ ...baseItem, wash_interval: 2, wears_since_wash: 4 })
    await waitFor(() => expect(screen.queryByRole('progressbar')).not.toBeInTheDocument())
    expect(screen.queryByText('Wears since wash: 4/2')).not.toBeInTheDocument()
    const input = startEditing()
    expect(input).toBeDisabled()
    expect(input).toHaveAccessibleDescription("This type uses manual washing.")
    expect(input).toHaveValue(2)
    rename('Renamed')
    expect(await save()).not.toHaveProperty('wash_interval')
  })

  it('clears an override and restores the default placeholder after reload', async () => {
    const { input } = await openEditor({ ...baseItem, wash_interval: 8, effective_wash_interval: 8 })
    fireEvent.change(input, { target: { value: '' } })
    expect((await save()).wash_interval).toBeNull()
    cleanup()
    const { input: reloaded } = await openEditor(baseItem)
    expect(reloaded).toHaveValue(null)
    expect(reloaded).toHaveAttribute('placeholder', 'Default: 2')
  })

  it('sets, clears, and sets an interval again', async () => {
    const { input, rerender } = await openEditor(baseItem)
    const show = (item: Item) => rerender(<ItemDetailDialog item={item} open onOpenChange={() => {}} />)
    fireEvent.change(input, { target: { value: '7' } })
    expect((await save()).wash_interval).toBe(7)
    show({ ...baseItem, wash_interval: 7, effective_wash_interval: 7 })
    fireEvent.change(startEditing(), { target: { value: '' } })
    expect((await save()).wash_interval).toBeNull()
    show(baseItem)
    fireEvent.change(startEditing(), { target: { value: '5' } })
    expect((await save()).wash_interval).toBe(5)
  })

  it('saves an untouched default as no override', async () => {
    await openEditor(baseItem)
    rename('Renamed')
    const body = await save()
    expect(body.name).toBe('Renamed')
    expect(body).not.toHaveProperty('wash_interval')
  })

  it.each(['1.5', '0', '101'])('rejects malformed interval %s before sending an update', async (value) => {
    const { input } = await openEditor(baseItem)
    fireEvent.change(input, { target: { value } })
    const saveButton = screen.getByRole('button', { name: 'Save' })
    expect(saveButton).toBeDisabled()
    fireEvent.click(saveButton)
    expect(api.patch).not.toHaveBeenCalled()
  })

  it.each(['-', '1e'])('blocks browser-reported incomplete input %s until corrected', async () => {
    const { input } = await openEditor({ ...baseItem, wash_interval: 8 })
    let badInput = true
    Object.defineProperty(input, 'validity', {
      configurable: true,
      get: () => ({ badInput }),
    })
    fireEvent.change(input, { target: { value: '' } })
    const saveButton = screen.getByRole('button', { name: 'Save' })
    expect(saveButton).toBeDisabled()
    fireEvent.click(saveButton)
    expect(api.patch).not.toHaveBeenCalled()
    badInput = false
    fireEvent.change(input, { target: { value: '4' } })
    expect(saveButton).toBeEnabled()
    expect((await save()).wash_interval).toBe(4)
  })

  it('allows other edits with an unchanged unlimited interval', async () => {
    await openEditor({ ...baseItem, wash_interval: 999, effective_wash_interval: 999 })
    rename('Renamed')
    expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled()
    const body = await save()
    expect(body.name).toBe('Renamed')
    expect(body).not.toHaveProperty('wash_interval')
  })
})
