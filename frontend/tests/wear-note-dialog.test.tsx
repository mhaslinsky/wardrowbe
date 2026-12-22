import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { OutfitRecordSections } from '@/components/outfit-record-sections'
import type { OutfitRecordDetail } from '@/lib/hooks/use-outfit-record'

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
