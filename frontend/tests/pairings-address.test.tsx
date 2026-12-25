import { beforeEach, expect, it, vi } from 'vitest'
import PairingsPage from '@/app/dashboard/pairings/page'

const redirect = vi.hoisted(() => vi.fn())
vi.mock('next/navigation', () => ({ redirect }))

beforeEach(() => redirect.mockReset())

it('leads an old Pairings link to Suggest', () => {
  PairingsPage()

  expect(redirect.mock.calls).toEqual([['/dashboard/suggest']])
})
