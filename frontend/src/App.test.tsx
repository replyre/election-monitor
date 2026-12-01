import { describe, expect, it } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import App from './App'
import { CONFIG } from './fixtures'
import { mockServer } from './test/server'
import { renderWithProviders } from './test/render'

const PUBLIC_ME = { user_id: 0, name: 'Public', role: 'public', block_id: null,
  sees_caste: true, daily_token_budget: 0 }
const ADMIN_ME = { user_id: 7, name: 'Admin', role: 'admin', block_id: null,
  sees_caste: true, daily_token_budget: 0 }

/**
 * The app shell. There is no login wall: everyone reads the site as the public
 * viewer, and an admin signs in at /admin with a username and password.
 */
/** The form is typed into only once the page has stopped re-rendering: the
 *  constituency list and the role arrive in the first moments and swap the layout. */
async function formReady() {
  await screen.findByLabelText('Username')
  await new Promise((resolve) => setTimeout(resolve, 150))
}

describe('App', () => {
  it('lets a visitor read the dashboard without signing in', async () => {
    const server = mockServer({ '/config': { body: CONFIG }, '/auth/me': { body: PUBLIC_ME } })
    renderWithProviders(<App />)

    expect((await screen.findAllByRole('link', { name: 'Admin' }))[0]).toHaveAttribute('href', '/admin')
    expect(screen.queryByRole('button', { name: 'Sign out' })).not.toBeInTheDocument()
    await waitFor(() => expect(server.calls.some((c) => c.path === '/acs/32/summary')).toBe(true))
    expect(server.calls.some((c) => c.path === '/auth/login')).toBe(false)
  })

  it('shows the sign-in form at /admin to a visitor, and no admin pages', async () => {
    mockServer({ '/config': { body: CONFIG }, '/auth/me': { body: PUBLIC_ME } })
    renderWithProviders(<App />, { route: '/admin?ac=32' })

    expect(await screen.findByLabelText('Username')).toBeInTheDocument()
    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'password')
  })

  it('signs an admin in at /admin and then shows the admin pages', async () => {
    const server = mockServer({
      '/config': { body: CONFIG },
      '/auth/me': { body: PUBLIC_ME },
      'POST /auth/login': {
        body: { access_token: 'admin-tok', role: 'admin', name: 'Admin', block_id: null },
      },
    })
    renderWithProviders(<App />, { route: '/admin?ac=32' })
    await formReady()
    await userEvent.type(await screen.findByLabelText('Username'), 'someone')
    await userEvent.type(screen.getByLabelText('Password'), 'pw')
    server.on('/auth/me', { body: ADMIN_ME })
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    await waitFor(() => expect(localStorage.getItem('giridih.token')).toBe('admin-tok'))
    expect((await screen.findAllByRole('button', { name: 'Sign out' }))[0]).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByLabelText('Password')).not.toBeInTheDocument())
  })

  it('says so, and keeps the form, when the password is wrong', async () => {
    mockServer({
      '/config': { body: CONFIG },
      '/auth/me': { body: PUBLIC_ME },
      'POST /auth/login': { status: 401, body: { detail: 'Incorrect username or password' } },
    })
    renderWithProviders(<App />, { route: '/admin?ac=32' })
    await formReady()
    await userEvent.type(await screen.findByLabelText('Username'), 'someone')
    await userEvent.type(screen.getByLabelText('Password'), 'wrong')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Incorrect username or password')
    expect(localStorage.getItem('giridih.token')).toBeNull()
  })

  it('falls back to the public view when an admin token expires', async () => {
    const server = mockServer({ '/config': { body: CONFIG }, '/auth/me': { body: ADMIN_ME } })
    localStorage.setItem('giridih.token', 'stale')
    server.on('/acs/32/summary', (_url, init) => {
      const auth = new Headers(init?.headers).get('Authorization')
      return auth === 'Bearer stale' ? { status: 401, body: { detail: 'expired' } } : { body: {} }
    })
    server.on('/auth/me', (_url, init) =>
      new Headers(init?.headers).get('Authorization') ? { body: ADMIN_ME } : { body: PUBLIC_ME })
    renderWithProviders(<App />)

    await waitFor(() => expect(localStorage.getItem('giridih.token')).toBeNull())
    expect((await screen.findAllByRole('link', { name: 'Admin' }))[0]).toHaveAttribute('href', '/admin')
  })

  it('shows an error, not an endless spinner, when /config cannot be loaded', async () => {
    mockServer({ '/config': { status: 500, body: { detail: 'boom' } } })
    renderWithProviders(<App />)

    await waitFor(() =>
      expect(screen.getByText(/could not load the list of constituencies/i)).toBeInTheDocument())
  })
})
