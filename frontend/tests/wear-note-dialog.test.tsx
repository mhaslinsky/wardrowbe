import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { OutfitRecordSections } from '@/components/outfit-record-sections'
import { api } from '@/lib/api'
import type { OutfitRecordDetail } from '@/lib/hooks/use-outfit-record'

vi.mock('@/lib/api', async (original) => ({
  ...await original<typeof import('@/lib/api')>(),
  api: { get: vi.fn(), post: vi.fn(async () => ({})) },
}))

const record = (suggested: number) => ({
  id: 'look', notes: null, photos: [], pieces: [], similar: [],
  suggested_dates: Array.from({ length: suggested }, (_, index) => ({ id: `row-${index}`, suggested_for: '2026-10-01', status: 'worn' })),
  wears: [{ id: 'wear', local_date: '2026-10-02', note: 'first', items: [], photos: [] }],
}) as unknown as OutfitRecordDetail

it('keeps what was typed when the record refreshes under the open dialog', () => {
  const client = new QueryClient()
  const page = (suggested: number) => (
    <QueryClientProvider client={client}><OutfitRecordSections record={record(suggested)} outfitId="look" /></QueryClientProvider>
  )
  const view = render(page(0))
  fireEvent.click(screen.getByRole('button', { name: /addNote/ }))
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'typed words' } })
  view.rerender(page(1))
  expect(screen.getByRole('textbox')).toHaveValue('typed words')
})

it('sends the ID of the wear whose Add note button was used', async () => {
  const two = { ...record(0), wears: [
    { id: 'newer', local_date: '2026-10-05', note: null, items: [], photos: [] },
    { id: 'older', local_date: '2026-10-02', note: null, items: [], photos: [] },
  ] } as unknown as OutfitRecordDetail
  render(<QueryClientProvider client={new QueryClient()}><OutfitRecordSections record={two} outfitId="look" /></QueryClientProvider>)
  fireEvent.click(screen.getAllByRole('button', { name: /addNote/ })[1])
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Too warm' } })
  fireEvent.click(screen.getByRole('button', { name: /submit/ }))
  await waitFor(() => expect(api.post).toHaveBeenCalledWith('/outfits/look/feedback', { wear_id: 'older', comment: 'Too warm' }))
})
