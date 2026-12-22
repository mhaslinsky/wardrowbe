import { expect, it } from 'vitest'
import { isWornSuggestion, type CalendarSuggestion, type WearEntry } from '@/lib/hooks/use-wears'

const suggestion = (id: string, pieces: string[], status = 'skipped') => ({
  id, outfit_id: 'look', suggested_for: '2026-10-15', occasion: 'casual', status, origin: 'on_demand',
  proposed_items: pieces.map((item_id, position) => ({ item_id, position, layer_type: null })),
}) as CalendarSuggestion
const wear = (pieces: string[], suggestion_id: string | null, swapped_suggestion_id: string | null = null) => ({
  wear_id: 'wear', local_date: '2026-10-15', suggestion_id, swapped_suggestion_id,
  outfit: { id: 'look', items: pieces.map((id) => ({ id })) },
}) as unknown as WearEntry

it.each([
  ['swapped socks', suggestion('one', ['shirt', 'red']), [wear(['shirt', 'blue'], 'one')], true],
  ['a piece deleted since', suggestion('one', ['shirt', 'gone']), [wear(['shirt'], 'one')], true],
  ['the other sock variant worn', suggestion('two', ['shirt', 'blue']), [wear(['shirt', 'red'], 'one')], false],
  ['swapped for another outfit', suggestion('one', ['shirt'], 'swapped'), [wear(['coat'], 'two', 'one')], true],
  ['an old worn row no wear names', suggestion('one', ['shirt'], 'worn'), [], true],
  ['a wear that names none', suggestion('one', ['shirt']), [wear(['shirt'], null)], false],
])('%s', (_name, row, wears, expected) => {
  expect(isWornSuggestion(row, wears)).toBe(expected)
})
