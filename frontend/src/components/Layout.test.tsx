import { describe, expect, it } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import Layout from './Layout'
import type { Me } from '../lib/api'
import { fakeAc, renderWithProviders } from '../test/render'

const me = { user_id: 1, name: 'Block user', role: 'block' as const, block_id: 3202,
  sees_caste: false, daily_token_budget: 1 }
const viewer = { user_id: 0, name: 'Public', role: 'public' as const, block_id: null,
  sees_caste: true, daily_token_budget: 0 }

describe('Layout', () => {
  it('offers an admin sign-in link, not a sign-out, to a public visitor - on phones too', async () => {
    renderWithProviders(<Layout me={viewer} ac={fakeAc(32)}>x</Layout>)
    expect(screen.queryByRole('button', { name: 'Sign out' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Menu' }))
    const sheets = screen.getAllByRole('navigation')
    expect(within(sheets[sheets.length - 1]).getByRole('link', { name: 'Admin' }))
      .toHaveAttribute('href', '/admin')
  })

  it('shows an admin a sign-out button that ends the session', async () => {
    localStorage.setItem('giridih.token', 'admin-tok')
    renderWithProviders(
      <Layout me={{ ...me, role: 'admin', sees_caste: true }} ac={fakeAc(32)}>x</Layout>)
    await userEvent.click(screen.getAllByRole('button', { name: 'Sign out' })[0])
    expect(localStorage.getItem('giridih.token')).toBeNull()
  })

  it('links to the field-team screens', () => {
    renderWithProviders(<Layout me={viewer} ac={fakeAc(32)}>x</Layout>)
    expect(screen.getAllByRole('link', { name: 'Field team' })[0]).toHaveAttribute('href', '/field/')
  })

  it('gives the public the same pages as an admin, and a block user fewer', async () => {
    const admin = { ...me, role: 'admin' as const, sees_caste: true }
    const pages = async (who: Me) => {
      const { unmount } = renderWithProviders(<Layout me={who} ac={fakeAc(32)}>x</Layout>)
      await userEvent.click(screen.getByRole('button', { name: 'Menu' }))
      const names = ['LS vs VS', 'Scenarios', 'Data status'].map(
        (n) => screen.queryAllByRole('link', { name: n }).length > 0)
      unmount()
      return names
    }
    expect(await pages(viewer)).toEqual([true, true, true])
    expect(await pages(viewer)).toEqual(await pages(admin))
    expect(await pages(me)).toEqual([false, false, true])
  })

  it('hides the strategist-only pages from a block user', async () => {
    renderWithProviders(<Layout me={me} ac={fakeAc(32)}>x</Layout>)
    await userEvent.click(screen.getByRole('button', { name: 'Menu' }))
    expect(screen.queryByRole('link', { name: 'LS vs VS' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Scenarios' })).not.toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: 'Compare' }).length).toBeGreaterThan(0)
  })

  it('shows them to a strategist', async () => {
    renderWithProviders(
      <Layout me={{ ...me, role: 'strategist', sees_caste: true }} ac={fakeAc(32)}>x</Layout>)
    await userEvent.click(screen.getByRole('button', { name: 'Menu' }))
    expect(screen.getAllByRole('link', { name: 'Scenarios' }).length).toBeGreaterThan(0)
  })
})
