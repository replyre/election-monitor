import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ChartColumn } from 'lucide-react'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import PartyChip from './PartyChip'
import { ErrorState, Loading } from './States'
import { api } from '../lib/api'
import { dateShort, num } from '../lib/format'
import { chartInk, partyColor } from '../lib/tokens'
import { LAPTOP, useMediaQuery } from '../lib/useMediaQuery'
import type { AcState } from '../lib/ac'

/**
 * Media pulse: what the press talks about in this constituency over 30 days -
 * party mentions and their weekly trend, the issues, and the places named.
 *
 * On the dashboard as a section of its own, and on the News page as the
 * column beside the stories (`layout="sidebar"`, below them on a phone) - for
 * this constituency, or for national news on the India tab. Same endpoint
 * (/news/summary), same wording: party figures are mentions in coverage, not
 * support.
 */

interface Example { news_id: number; title: string; url: string; source: string | null; published: string | null }

interface Place {
  place?: string; ac_number?: number | null; name_en: string; name_hi: string
  kind?: string; items: number
}

export interface Summary {
  since: string; days: number; scope: 'ac' | 'state' | 'national'
  totals: { items: number; political: number; with_party: number; rules_labelled: number
            llm_labelled: number; with_tone: number; unlabelled: number }
  last_crawled: string | null
  parties: Array<{ party: string; items: number; share_pct: number }>
  party_weeks: Array<{ week: string; party: string; items: number }>
  issues: Array<{ issue: string; items: number; examples: Example[] }>
  other_items: number
  places?: Place[]
}

const TREND_PARTIES = 5

/** Issue values are stable keys shared with the backend; the label is translated. */
export function useIssueLabel() {
  const { t } = useTranslation()
  return (issue: string) => t(`news.issue.${issue}`, { defaultValue: issue })
}

export default function MediaPulse({ ac, scope = 'ac', layout = 'dashboard' }:
  { ac: AcState; scope?: 'ac' | 'national'; layout?: 'dashboard' | 'sidebar' }) {
  const { t } = useTranslation()
  const issueLabel = useIssueLabel()
  const sidebar = layout === 'sidebar'
  const laptop = useMediaQuery(LAPTOP)
  // National coverage moves fast: a week says more than a month there.
  const days = scope === 'national' ? 7 : 30
  const summary = useQuery<Summary>({
    queryKey: ['news-summary', ac.acNumber, scope, days],
    queryFn: () => api.get(ac.path(`/news/summary?days=${days}&scope=${scope}`)),
    enabled: ac.acNumber !== null,
  })
  const s = summary.data
  const headingId = `media-pulse-heading-${layout}`
  return (
    <section className="space-y-3" aria-labelledby={headingId}>
      <div className="flex flex-wrap items-baseline gap-x-2">
        <h2 id={headingId} className="text-base font-semibold">
          {scope === 'national' ? t('pulse.headingNational') : t('pulse.heading')}
        </h2>
        <span className="text-2xs" style={{ color: 'var(--text-muted)' }}>
          {s ? t('pulse.caption', { items: num(s.totals.items), days: s.days }) : null}
        </span>
        {!sidebar && (
          <Link to="/news" className="ml-auto text-xs font-medium underline-offset-2 hover:underline">
            {t('pulse.readNews')}
          </Link>
        )}
      </div>
      {summary.isLoading && <Loading />}
      {summary.isError && <ErrorState error={summary.error} onRetry={() => void summary.refetch()} />}
      {s && s.totals.items === 0 && (
        <p className="text-sm" style={{ color: 'var(--text-muted)' }}>{t('pulse.empty')}</p>
      )}
      {s && s.totals.items > 0 && (sidebar ? (
        // Beside the news: one chart, its sentence first; the rest one tap
        // away on a phone, open on a laptop where there is room.
        <>
          <PartyPanel summary={s} trend={false} />
          <details key={laptop ? 'laptop' : 'phone'} open={laptop} className="card">
            <summary className="flex min-h-12 cursor-pointer select-none items-center gap-2 px-4 text-sm font-semibold">
              <ChartColumn aria-hidden size={20} strokeWidth={2.25} />{t('pulse.moreFigures')}
            </summary>
            <div className="grid grid-cols-1 gap-3 px-3 pb-3 md:grid-cols-2 lg:grid-cols-1">
              <TrendPanel summary={s} />
              {/* The issue list is Jharkhand's local issues: not for national news. */}
              {scope === 'ac' && <IssuePanel summary={s} issueLabel={issueLabel} />}
              {scope === 'ac' && (s.places ?? []).length > 0 && <PlacesPanel summary={s} />}
            </div>
          </details>
          {s.totals.rules_labelled > 0 && (
            <p className="text-2xs" style={{ color: 'var(--text-muted)' }}>{t('news.rulesNote')}</p>
          )}
        </>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            <PartyPanel summary={s} />
            {scope === 'ac' && <IssuePanel summary={s} issueLabel={issueLabel} />}
          </div>
          {scope === 'ac' && (s.places ?? []).length > 0 && <PlacesPanel summary={s} />}
          {s.totals.rules_labelled > 0 && (
            <p className="text-2xs" style={{ color: 'var(--text-muted)' }}>{t('news.rulesNote')}</p>
          )}
        </>
      ))}
    </section>
  )
}

function PlacesPanel({ summary }: { summary: Summary }) {
  const { t, i18n } = useTranslation()
  const hi = i18n.language === 'hi'
  const places = (summary.places ?? []).slice(0, 10)
  const max = Math.max(1, ...places.map((p) => p.items))
  return (
    <section className="card px-4 py-3">
      <h2 className="text-sm font-semibold">{t('news.wherePanel')}</h2>
      <p className="text-2xs" style={{ color: 'var(--text-muted)' }}>
        {t('pulse.whereCaption')}
      </p>
      {places.length === 0 ? (
        <p className="mt-2 text-sm" style={{ color: 'var(--text-muted)' }}>{t('news.noPlaces')}</p>
      ) : (
        <ul className="mt-2 space-y-1.5">
          {places.map((p) => (
            <li key={p.place ?? `ac-${p.ac_number ?? 'rest'}`}
                className="grid grid-cols-[minmax(0,7rem)_1fr_2.5rem] items-center gap-2">
              <span className="truncate text-xs font-medium">{hi ? p.name_hi : p.name_en}</span>
              <span className="h-2 rounded-full" style={{ background: 'var(--surface-2)' }}>
                <span className="block h-2 rounded-full"
                      style={{ width: `${(100 * p.items) / max}%`, background: 'var(--seq-4)' }} />
              </span>
              <span className="text-right text-xs tabular-nums">{num(p.items)}</span>
            </li>
          ))}
        </ul>
      )}
      {summary.scope === 'ac' && (
        <p className="mt-2 text-2xs" style={{ color: 'var(--text-muted)' }}>{t('news.panchayatPending')}</p>
      )}
    </section>
  )
}

function PartyPanel({ summary, trend = true }: { summary: Summary; trend?: boolean }) {
  const { t } = useTranslation()
  const max = Math.max(1, ...summary.parties.map((p) => p.items))
  const top = summary.parties[0]
  return (
    <section className="card px-4 py-3">
      <h2 className="text-sm font-semibold">{t('news.partyPosition')}</h2>
      {top && (
        // The chart's point in words first, for readers who skip charts.
        <p className="news-copy mt-1 text-sm">
          {t('pulse.takeaway', { party: top.party, share: top.share_pct.toFixed(0) })}
        </p>
      )}
      <p className="text-2xs" style={{ color: 'var(--text-muted)' }}>{t('news.partyCaption')}</p>
      {summary.parties.length === 0 ? (
        <p className="mt-2 text-sm" style={{ color: 'var(--text-muted)' }}>{t('news.noParties')}</p>
      ) : (
        <ul className="mt-2 space-y-1.5">
          {summary.parties.map((p) => (
            <li key={p.party} className="grid grid-cols-[4.5rem_1fr_auto] items-center gap-2">
              <PartyChip abbr={p.party} size="md" />
              <span className="h-2.5 rounded-full" style={{ background: 'var(--surface-2)' }}>
                <span className="block h-2.5 rounded-full"
                      style={{ width: `${(100 * p.items) / max}%`, background: partyColor(p.party) }} />
              </span>
              <span className="text-right text-xs tabular-nums">
                {t('news.partyItems', { items: num(p.items), share: p.share_pct.toFixed(0) })}
              </span>
            </li>
          ))}
        </ul>
      )}
      {trend && <PartyTrend summary={summary} />}
    </section>
  )
}

function TrendPanel({ summary }: { summary: Summary }) {
  const { t } = useTranslation()
  if (summary.party_weeks.length === 0) return null
  return (
    <section className="card px-4 py-3">
      <h2 className="text-sm font-semibold">{t('news.weeklyTrend')}</h2>
      <PartyTrend summary={summary} bare />
    </section>
  )
}

/** Weekly mentions of the leading parties, one line each. */
function PartyTrend({ summary, bare = false }: { summary: Summary; bare?: boolean }) {
  const { t, i18n } = useTranslation()
  const ink = chartInk()
  const trendParties = useMemo(
    () => summary.parties.slice(0, TREND_PARTIES).map((p) => p.party), [summary.parties])

  // One row per week, one column per party, for the trend lines.
  const weeks = useMemo(() => {
    const byWeek = new Map<string, Record<string, number | string>>()
    for (const r of summary.party_weeks) {
      if (!trendParties.includes(r.party)) continue
      const row = byWeek.get(r.week) ?? { week: r.week }
      row[r.party] = r.items
      byWeek.set(r.week, row)
    }
    return [...byWeek.values()]
      .sort((a, b) => String(a.week).localeCompare(String(b.week)))
      .map((row) => Object.fromEntries([
        ['week', row.week], ...trendParties.map((p) => [p, row[p] ?? 0]),
      ]))
  }, [summary.party_weeks, trendParties])

  if (weeks.length < 2) return null
  return (
    <>
      {!bare && <h3 className="mt-3 text-xs font-semibold">{t('news.weeklyTrend')}</h3>}
      <div className="mt-1" style={{ height: 160 }}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={weeks} margin={{ top: 6, right: 12, left: -16, bottom: 0 }}>
            <CartesianGrid vertical={false} stroke={ink.grid} />
            <XAxis dataKey="week" tick={{ fontSize: 11, fill: ink.label }}
                   tickFormatter={(w: string) => dateShort(w, i18n.language).replace(/\s*\d{4}$/, '')}
                   axisLine={{ stroke: ink.axis }} tickLine={false} />
            <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: ink.label }}
                   axisLine={false} tickLine={false} />
            <Tooltip contentStyle={{ background: ink.surface, border: `1px solid ${ink.grid}`,
                                     borderRadius: 8, fontSize: 12, color: ink.text }}
                     labelFormatter={(w: string) => t('news.weekOf', { date: dateShort(w, i18n.language) })} />
            {trendParties.map((p) => (
              <Line key={p} type="monotone" dataKey={p} stroke={partyColor(p)} strokeWidth={2}
                    dot={false} isAnimationActive={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </>
  )
}

function IssuePanel({ summary, issueLabel }:
  { summary: Summary; issueLabel: (i: string) => string }) {
  const { t } = useTranslation()
  const max = Math.max(1, ...summary.issues.map((i) => i.items))
  return (
    <section className="card px-4 py-3">
      <h2 className="text-sm font-semibold">{t('news.inTheNews')}</h2>
      <p className="text-2xs" style={{ color: 'var(--text-muted)' }}>
        {t('news.issueCaption', { other: num(summary.other_items) })}
      </p>
      {summary.issues.length === 0 ? (
        <p className="mt-2 text-sm" style={{ color: 'var(--text-muted)' }}>{t('news.noIssues')}</p>
      ) : (
        <ul className="mt-2 space-y-2">
          {summary.issues.slice(0, 8).map((i) => (
            <li key={i.issue}>
              <div className="grid grid-cols-[minmax(0,7rem)_1fr_2.5rem] items-center gap-2">
                <span className="truncate text-xs font-medium">{issueLabel(i.issue)}</span>
                <span className="h-2 rounded-full" style={{ background: 'var(--surface-2)' }}>
                  <span className="block h-2 rounded-full"
                        style={{ width: `${(100 * i.items) / max}%`, background: 'var(--seq-5)' }} />
                </span>
                <span className="text-right text-xs tabular-nums">{num(i.items)}</span>
              </div>
              {i.examples.map((e) => (
                <a key={e.news_id} href={e.url} target="_blank" rel="noopener noreferrer"
                   className="mt-0.5 block truncate pl-2 text-2xs underline-offset-2 hover:underline"
                   style={{ color: 'var(--text-secondary)' }}>
                  {e.title}
                </a>
              ))}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
