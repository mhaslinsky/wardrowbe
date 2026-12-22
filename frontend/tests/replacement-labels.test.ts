import { expect, it } from 'vitest'
import { replacementLabels } from '@/lib/outfits/replacement-labels'
import type { Outfit } from '@/lib/hooks/use-outfits'

const words = {
  occasion: (key: string) => `occasion ${key}`,
  type: (type: string) => `a ${type}`,
  list: (names: string[]) => names.join(' + '),
  withPieces: (name: string, pieces: string) => `${name}: ${pieces}`,
  numbered: (label: string, number: number) => `${label} (${number})`,
}
const choice = (id: string, name: string | null, pieces: [string | null, string][]) => ({
  id, name, occasion: 'casual', items: pieces.map(([piece, type]) => ({ name: piece, type })),
}) as unknown as Outfit

it('leaves a distinct name alone', () => {
  expect(replacementLabels([choice('a', 'Office', []), choice('b', 'Park', [])], 'worn', words)).toEqual(['Office', 'Park'])
})

it('names the pieces of choices that would read the same, by type when a name is missing', () => {
  const twins = [choice('a', null, [[null, 'shirt'], ['Red', 'socks']]), choice('b', null, [[null, 'shirt'], [null, 'socks']])]
  expect(replacementLabels(twins, 'worn', words)).toEqual(['occasion casual: a shirt + Red', 'occasion casual: a shirt + a socks'])
})

it('names the pieces of a lone variant of the worn outfit', () => {
  expect(replacementLabels([choice('worn', 'Office', [['Tee', 'shirt']])], 'worn', words)).toEqual(['Office: Tee'])
})

it('numbers choices whose pieces also read the same', () => {
  const same = choice('a', 'Office', [[null, 'socks']])
  expect(replacementLabels([same, { ...same, id: 'b' }], 'worn', words)).toEqual(['Office: a socks (1)', 'Office: a socks (2)'])
})
