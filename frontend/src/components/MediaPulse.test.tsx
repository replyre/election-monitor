import { describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'

import MediaPulse from './MediaPulse'
import { mockServer } from '../test/server'
import { fakeAc, renderWithProviders } from '../test/render'

// These panels were on the News page; the claims they make are unchanged.
describe('MediaPulse', () => {
  it('shows party position as mentions, not support', async () => {
    mockServer()
    renderWithProviders(<MediaPulse ac={fakeAc(32)} />)
    expect(await screen.findByText('Party position in the news')).toBeInTheDocument()
    expect(screen.getByText(/not how many people support it/)).toBeInTheDocument()
    expect(screen.getAllByText('1 · 50%')).toHaveLength(2)
  })

  it('says when items were labelled by keyword rules and tone is not analysed', async () => {
    mockServer()
    renderWithProviders(<MediaPulse ac={fakeAc(32)} />)
    expect(await screen.findByText(/Tone is not analysed yet/)).toBeInTheDocument()
  })

  it('links to the news itself', async () => {
    mockServer()
    renderWithProviders(<MediaPulse ac={fakeAc(32)} />)
    expect(await screen.findByRole('link', { name: 'Read the news' })).toHaveAttribute('href', '/news')
  })
})
