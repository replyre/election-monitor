import { beforeEach, describe, expect, it } from 'vitest'
import { fireEvent, screen, within } from '@testing-library/react'

import News from '../News'
import { mockServer } from '../../test/server'
import { fakeAc, renderWithProviders } from '../../test/render'

const story = (extra: object) => ({
  news_id: 1, published: '2026-09-30', source: 'Prabhat Khabar', title: 'Water crisis in Pirtand',
  summary_hi: null, summary_en: 'Hand pumps dry', issues: ['water'], parties: [], url: 'https://x',
  ...extra,
})

describe('News', () => {
  beforeEach(() => window.localStorage.clear())

  it('opens on My area with the briefing points and their sources', async () => {
    const server = mockServer()
    renderWithProviders(<News ac={fakeAc(32)} />)
    expect(await screen.findByText('Drinking-water crisis in four Parasnath villages')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'My area' })).toHaveAttribute('aria-selected', 'true')
    // every point says where it comes from
    expect(screen.getAllByText('1 source').length).toBeGreaterThan(0)
    // each point has a topic icon with its word
    expect(screen.getAllByRole('img', { name: 'Water' }).length).toBeGreaterThan(0)
    expect(screen.getAllByRole('button', { name: /Share/ }).length).toBe(2)
    expect(server.calls.some((c) => c.path === '/acs/32/news/brief?portion=area')).toBe(true)
  })

  it('switches to India and asks for the national portion', async () => {
    const server = mockServer()
    renderWithProviders(<News ac={fakeAc(32)} />)
    await screen.findByText('Drinking-water crisis in four Parasnath villages')
    fireEvent.click(screen.getByRole('tab', { name: 'India' }))
    expect(await screen.findByText("Lok Sabha debates the women's reservation bill")).toBeInTheDocument()
    expect(server.calls.some((c) => c.path === '/acs/32/news/brief?portion=national')).toBe(true)
  })

  it('puts Parliament in a block of its own on the India tab', async () => {
    const pt = (en: string, topic: string, id: number) => ({ headline_hi: '', headline_en: en,
      why_hi: '', why_en: 'Because.', topic, news_ids: [id], sources: [] })
    mockServer({ '/acs/32/news/brief': { body: {
      portion: 'national', last_crawled: null,
      sections: [{ kind: 'national', stories: [], brief: {
        brief_id: 1, generated_at: '2026-09-30T08:00:00Z', window_from: '2026-09-28',
        window_to: '2026-09-30', item_count: 6, model: 'x',
        points: [pt('Bill passed', 'parliament', 1), pt('Floods in Assam', 'other', 2),
                 pt('Question hour', 'parliament', 3)] } }],
    } } })
    renderWithProviders(<News ac={fakeAc(32)} />, { route: '/news?portion=national' })
    expect(await screen.findByRole('heading', { name: 'In Parliament' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Across the country' })).toBeInTheDocument()
    expect(screen.getAllByText(/Why it matters:/).length).toBe(3)
  })

  it('remembers the last briefing for a slow connection', async () => {
    mockServer()
    renderWithProviders(<News ac={fakeAc(32)} />)
    await screen.findByText('Drinking-water crisis in four Parasnath villages')
    expect(window.localStorage.getItem('giridih.news-brief.32.area')).toContain('Parasnath')
  })

  it('without a briefing, says so and still lists the stories', async () => {
    mockServer({ '/acs/32/news/brief': { body: {
      portion: 'area', last_crawled: null,
      sections: [{ kind: 'ac', brief: null, stories: [story({})] },
                 { kind: 'state', brief: null, stories: [] }],
    } } })
    renderWithProviders(<News ac={fakeAc(32)} />)
    expect(await screen.findByText('Water crisis in Pirtand')).toBeInTheDocument()
    expect(screen.getAllByText(/summary for this section is not ready yet/).length).toBe(2)
    expect(screen.getByText('Hand pumps dry')).toBeInTheDocument()
  })

  it('shows a few stories and the rest on request', async () => {
    const many = Array.from({ length: 12 }, (_, i) => story({ news_id: i + 1, title: `Story ${i + 1}` }))
    mockServer({ '/acs/32/news/brief': { body: {
      portion: 'area', last_crawled: null,
      sections: [{ kind: 'ac', brief: null, stories: many }, { kind: 'state', brief: null, stories: [] }],
    } } })
    renderWithProviders(<News ac={fakeAc(32)} />)
    await screen.findByText('Story 1')
    expect(screen.queryByText('Story 12')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Show all 12' }))
    expect(screen.getByText('Story 12')).toBeInTheDocument()
  })

  it('search is folded away and asks /news only once opened', async () => {
    const server = mockServer({ '/acs/32/news': { body: {
      rows: [story({ similarity: 0.82 })], count: 1, issues: [] } } })
    renderWithProviders(<News ac={fakeAc(32)} />)
    await screen.findByText('Drinking-water crisis in four Parasnath villages')
    expect(server.calls.some((c) => c.path.startsWith('/acs/32/news?'))).toBe(false)
    const search = screen.getByText(/Search all news/)
    fireEvent.click(search)
    const box = search.closest('details') as HTMLElement
    expect(await within(box).findByText(/82% match/)).toBeInTheDocument()
    expect(document.body.textContent).not.toMatch(/NaN/)
  })

  it('never renders "NaN% match" for an item without a similarity score', async () => {
    mockServer({ '/acs/32/news': { body: { rows: [story({})], count: 1, issues: [] } } })
    renderWithProviders(<News ac={fakeAc(32)} />)
    fireEvent.click(await screen.findByText(/Search all news/))
    expect(await screen.findAllByText('Water crisis in Pirtand')).not.toHaveLength(0)
    expect(document.body.textContent).not.toMatch(/NaN/)
  })
})
