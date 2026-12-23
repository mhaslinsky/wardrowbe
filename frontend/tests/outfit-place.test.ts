import { expect, it } from 'vitest'
import { currentPlace } from '@/lib/places'

it.each([
  ['/dashboard/outfits/o1', 'history'],
  ['/dashboard/outfits', 'build'],
  ['/dashboard/outfits/new', 'build'],
])('marks the place for %s', (path, place) => {
  expect(currentPlace(path, 'phone')).toBe(place)
  expect(currentPlace(path, 'top')).toBe(place)
})
