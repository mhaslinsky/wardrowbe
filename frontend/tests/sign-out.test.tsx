import React from 'react'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { signOut } from 'next-auth/react'
import MorePage from '@/app/dashboard/more/page'
import { queryKeys } from '@/lib/hooks/query-keys'

vi.mock('@/components/locale-switcher', () => ({ LocaleSwitcher: () => null }))
vi.mock('@/lib/hooks/use-auth', () => ({ useAuth: () => ({ user: null }) }))

function mockAuthConfig(forwardAuth: boolean) {
  global.fetch = vi.fn(() =>
    Promise.resolve(
      new Response(
        JSON.stringify({
          oidc: { enabled: false, issuer_url: null, client_id: null },
          dev_mode: false,
          forward_auth: forwardAuth,
          mobile_notice: null,
        }),
        { status: 200 }
      )
    )
  ) as unknown as typeof fetch
}

function renderMore() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MorePage />
    </QueryClientProvider>
  )
  return client
}

describe('sign out from More', () => {
  const originalLocation = window.location
  const assign = vi.fn()

  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(signOut).mockResolvedValue(undefined as never)
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: { ...originalLocation, assign },
    })
  })

  afterEach(() => {
    Object.defineProperty(window, 'location', { configurable: true, value: originalLocation })
  })

  it('ends the proxy session through /auth/logout in forward-auth mode', async () => {
    mockAuthConfig(true)
    const client = renderMore()
    await waitFor(() => expect(client.getQueryData(queryKeys.authConfig)).toBeDefined())

    fireEvent.click(screen.getByRole('button', { name: 'signOut' }))

    await waitFor(() => expect(assign).toHaveBeenCalledWith('/auth/logout'))
    expect(signOut).not.toHaveBeenCalled()
  })

  it('ends the proxy session through /auth/logout when the auth config could not be read', async () => {
    global.fetch = vi.fn(() => Promise.resolve(new Response('{}', { status: 503 }))) as unknown as typeof fetch
    const client = renderMore()
    await waitFor(() => expect(client.getQueryState(['auth-config'])?.status).toBe('error'))

    fireEvent.click(screen.getByRole('button', { name: 'signOut' }))

    await waitFor(() => expect(assign).toHaveBeenCalledWith('/auth/logout'))
    expect(signOut).not.toHaveBeenCalled()
  })

  it('keeps the NextAuth sign-out redirect outside forward-auth mode', async () => {
    mockAuthConfig(false)
    const client = renderMore()
    await waitFor(() => expect(client.getQueryData(queryKeys.authConfig)).toBeDefined())

    fireEvent.click(screen.getByRole('button', { name: 'signOut' }))

    await waitFor(() => expect(signOut).toHaveBeenCalledWith({ callbackUrl: '/login' }))
    expect(assign).not.toHaveBeenCalled()
  })
})

it('waits for a config that arrives after the press before choosing how to sign out', async () => {
  vi.mocked(signOut).mockClear()
  let answer: (response: Response) => void = () => {}
  global.fetch = vi.fn(() => new Promise<Response>((resolve) => { answer = resolve })) as unknown as typeof fetch
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><MorePage /></QueryClientProvider>)
  await waitFor(() => expect(fetch).toHaveBeenCalled())

  fireEvent.click(screen.getByRole('button', { name: 'signOut' }))
  expect(signOut).not.toHaveBeenCalled()
  answer(new Response(JSON.stringify({ forward_auth: false }), { status: 200 }))

  await waitFor(() => expect(signOut).toHaveBeenCalledWith({ callbackUrl: '/login' }))
  expect(fetch).toHaveBeenCalledTimes(1)
})
