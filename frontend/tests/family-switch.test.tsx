import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import FamilyPage from '@/app/dashboard/family/page'
import FamilyFeedPage from '@/app/dashboard/family/feed/page'
import InvitePage from '@/app/invite/page'
import OnboardingPage from '@/app/onboarding/page'

const state = vi.hoisted(() => ({ family: false, redirect: vi.fn(), replace: vi.fn() }))

vi.mock('@/lib/feature-switches', () => ({
  PAIRINGS_ENABLED: false,
  get FAMILY_ENABLED() {
    return state.family
  },
}))
const router = { push: vi.fn(), replace: state.replace }
vi.mock('next/navigation', () => ({
  redirect: (url: string) => {
    state.redirect(url)
    throw new Error('redirected')
  },
  useRouter: () => router,
  usePathname: () => '/dashboard',
  useSearchParams: () => new URLSearchParams('token=abc'),
}))
vi.mock('next-auth/react', () => ({ useSession: () => ({ status: 'authenticated', data: {} }) }))
vi.mock('@/lib/hooks/use-auth', () => ({
  useAuth: () => ({ user: { onboarding_completed: false }, isAuthenticated: true, isLoading: false, session: null }),
}))

const show = (page: ReactNode) =>
  render(<QueryClientProvider client={new QueryClient()}>{page}</QueryClientProvider>)

afterEach(() => {
  state.family = false
  vi.clearAllMocks()
  vi.restoreAllMocks()
})

it.each([['Family', FamilyPage], ['Family Feed', FamilyFeedPage]])('sends the %s address to More while it is off', (_name, Page) => {
  vi.spyOn(console, 'error').mockImplementation(() => {})
  expect(() => show(<Page />)).toThrow('redirected')
  expect(state.redirect).toHaveBeenCalledWith('/dashboard/more')
})

it('sends an invite link to Today while it is off', () => {
  show(<InvitePage />)
  expect(state.replace).toHaveBeenCalledWith('/dashboard')
  expect(screen.queryByText('invite.title')).toBeNull()
})

it('shows the invite while it is on', () => {
  state.family = true
  show(<InvitePage />)
  expect(state.replace).not.toHaveBeenCalled()
  expect(screen.getByText('invite.title')).toBeInTheDocument()
})

it.each([false, true])('with the switch %s, Welcome names sharing with family only when it is on', (family) => {
  state.family = family
  show(<OnboardingPage />)
  expect(screen.queryAllByText('welcome.feature3')).toHaveLength(family ? 1 : 0)
})

it.each([[false, 'location.title'], [true, 'family.title']])('with the switch %s, setup goes from Welcome to %s', (family, title) => {
  state.family = family
  show(<OnboardingPage />)
  fireEvent.click(screen.getByRole('button', { name: 'welcome.getStarted' }))
  expect(screen.getByRole('heading', { name: title })).toBeInTheDocument()
})

it('ends setup after the last step while it is off', () => {
  show(<OnboardingPage />)
  fireEvent.click(screen.getByRole('button', { name: 'welcome.getStarted' }))
  const skip = () => fireEvent.click(screen.getByRole('button', { name: /skip/i }))
  skip()
  skip()
  skip()
  expect(screen.queryByRole('button', { name: /skip/i })).toBeNull()
  expect(screen.queryByRole('button', { name: 'back' })).toBeNull()
})
