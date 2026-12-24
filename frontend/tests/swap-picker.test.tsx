import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { SwapPicker } from '@/components/swap-picker'
import type { Item, Outfit } from '@/lib/types'

const state = vi.hoisted(() => ({ items: [] as Item[] }))
vi.mock('@/lib/hooks/use-items', () => ({
  useItemPages: () => ({ items: state.items, isLoading: false, isFetching: false, hasMore: false, isError: false }),
}))
const item = (id: string, type = 'shirt', extra = {}) => ({ id, name: id, type, status: 'ready', needs_wash: false, is_archived: false, ...extra } as Item)
const outfit = (...items: Item[]) => ({ id: 'look', name: 'Look', items } as unknown as Outfit)

it('swaps in a clean piece of the same slot and sends the full list', () => {
  state.items = [item('clean', 't-shirt'), item('dirty', 'shirt', { needs_wash: true }), item('archived', 'shirt', { is_archived: true }), item('processing', 'shirt', { status: 'processing' }), item('boots', 'boots')]
  const confirm = vi.fn()
  render(<SwapPicker outfit={outfit(item('shirt'), item('pants', 'pants'))} onConfirm={confirm} />)
  for (const name of ['dirty', 'archived', 'processing', 'boots']) expect(screen.queryByRole('option', { name })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'wore' })).toBeDisabled()
  fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: 'clean' } })
  fireEvent.click(screen.getByRole('button', { name: 'wore' }))
  expect(confirm).toHaveBeenCalledWith(['clean', 'pants'])
})

it('requires complete body slots and leaves out pieces already in the outfit', () => {
  state.items = [item('top'), item('other-dress', 'dress'), item('new-dress', 'dress')]
  render(<SwapPicker outfit={outfit(item('dress', 'dress'), item('other-dress', 'dress'))} onConfirm={vi.fn()} />)
  expect(Array.from(screen.getAllByRole('combobox')[0].querySelectorAll('option'), (option) => option.value)).toEqual(['dress', 'new-dress'])
})
