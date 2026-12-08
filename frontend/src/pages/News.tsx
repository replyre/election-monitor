import { useEffect, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import {
  FileText, House, Landmark, Lightbulb, Newspaper, Search, Share2, Square, Volume2,
} from 'lucide-react'

import MediaPulse, { useIssueLabel } from '../components/MediaPulse'
import PartyChip from '../components/PartyChip'
import { Empty, ErrorState, Loading } from '../components/States'
import { api } from '../lib/api'
import { dateShort } from '../lib/format'
import { useSpeech } from '../lib/speech'
import { topicColor, topicIcon, topicOfIssues, topicWash } from '../lib/topics'
import type { AcState } from '../lib/ac'

/**
 * News, built for a phone and for a reader who finds reading hard.
 *
 * Two places, picked with two big tabs: My area (this constituency, then
 * Jharkhand) and India (what was said in Parliament, then the country).
 * Each opens with the main points (GET /news/brief, written by news/brief.py):
 *
 *   - three points on the first screen, the rest one tap away - readers stop
 *     after a handful, so the first three carry the day;
 *   - each point: a picture for its topic, what happened in bold, one line on
 *     why it matters, the newspaper it came from (always visible), and three
 *     big buttons: sources, listen, share;
 *
 * Then the stories, sorted into topics (Election, Water, Roads...) that the
 * reader can pick from a row of chips, newest first in each. Search
 * over every item is folded away at the bottom. Charts (components/MediaPulse)
 * sit beside the reading on a laptop and below it on a phone.
 *
 * Design rules: NN/g (lower-literacy readers, carousels, first screen), Axios
 * Smart Brevity (what's new / why it matters), UX4G (Hindi type: line height
 * 1.8), Material 3 (48px touch targets), AP (label AI writing).
 */

type Portion = 'area' | 'national'
type Kind = 'ac' | 'state' | 'national'

export interface Story {
  news_id: number; published: string | null; source: string | null; title: string
  summary_hi: string | null; summary_en: string | null
  issues: string[] | null; parties: string[] | null
  url: string; scope?: string | null; relevance?: number | null
  label_method?: 'rules' | 'llm' | null; similarity?: number | null
}

interface Source { news_id: number; title: string; url: string; source: string | null; published: string | null }

export interface Point {
  headline_hi: string; headline_en: string; why_hi: string; why_en: string
  topic?: string; news_ids: number[]; sources?: Source[]
}

export interface Brief {
  brief_id: number; generated_at: string; window_from: string; window_to: string
  points: Point[]; item_count: number; model: string
}

export interface BriefResponse {
  portion: Portion
  sections: Array<{ kind: Kind; brief: Brief | null; stories: Story[] }>
  last_crawled: string | null
}

const FIRST_POINTS = 3

/** The reader's language first, else the other one. */
const pick = (hi: boolean, a: string | null | undefined, b: string | null | undefined) =>
  (hi ? a || b : b || a) || null

/** "2 hours ago"; a date once it is over a day old. */
function ago(value: string | null, lang: string): string {
  if (!value) return '—'
  const then = new Date(value).getTime()
  if (Number.isNaN(then)) return value
  const minutes = Math.round((Date.now() - then) / 60000)
  const rtf = new Intl.RelativeTimeFormat(lang.startsWith('hi') ? 'hi-IN' : 'en-IN',
                                          { numeric: 'auto' })
  if (minutes < 60) return rtf.format(-Math.max(minutes, 1), 'minute')
  if (minutes < 24 * 60) return rtf.format(-Math.round(minutes / 60), 'hour')
  return dateShort(value, lang)
}

const dayKey = (d: Date) => `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`

/** 0 for today, 1 for yesterday, 2 for older, null when undated. */
function daysOld(published: string | null): number | null {
  if (!published) return null
  const d = new Date(`${published.slice(0, 10)}T00:00:00`)
  if (Number.isNaN(d.getTime())) return null
  const today = new Date()
  if (dayKey(d) === dayKey(today)) return 0
  const yesterday = new Date(today)
  yesterday.setDate(today.getDate() - 1)
  return dayKey(d) === dayKey(yesterday) ? 1 : 2
}

function dayLabel(published: string | null, t: (k: string) => string, lang: string): string {
  const age = daysOld(published)
  if (age === null) return t('news.undated')
  if (age === 0) return t('news.today')
  if (age === 1) return t('news.yesterday')
  return dateShort(published, lang)
}

/** The last briefing seen, kept on the phone: on a slow or dropped connection
 *  the page opens with it at once and refreshes when the network answers. */
const cacheKey = (ac: number | null, portion: Portion) => `giridih.news-brief.${ac}.${portion}`
function readCache(ac: number | null, portion: Portion): BriefResponse | undefined {
  try {
    const raw = window.localStorage.getItem(cacheKey(ac, portion))
    return raw ? (JSON.parse(raw) as BriefResponse) : undefined
  } catch {
    return undefined
  }
}

export default function News({ ac }: { ac: AcState }) {
  const { t, i18n } = useTranslation()
  const hi = i18n.language === 'hi'
  const [params, setParams] = useSearchParams()
  const portion: Portion = params.get('portion') === 'national' ? 'national' : 'area'
  const setPortion = (value: Portion) => {
    const next = new URLSearchParams(params)
    if (value === 'area') next.delete('portion')
    else next.set('portion', value)
    setParams(next, { replace: true })
  }
  const acName = ac.ac ? (hi ? ac.ac.name_hi : ac.ac.name_en) : t('news.thisAc')

  const brief = useQuery<BriefResponse>({
    queryKey: ['news-brief', ac.acNumber, portion],
    queryFn: () => api.get(ac.path(`/news/brief?portion=${portion}`)),
    enabled: ac.acNumber !== null,
    initialData: () => readCache(ac.acNumber, portion),
    initialDataUpdatedAt: 0, // a cached briefing is shown, then always refreshed
  })
  const d = brief.data
  useEffect(() => {
    if (!d || brief.dataUpdatedAt === 0) return
    try {
      window.localStorage.setItem(cacheKey(ac.acNumber, portion), JSON.stringify(d))
    } catch {
      // storage full or disabled: the page still works, just not offline
    }
  }, [d, ac.acNumber, portion, brief.dataUpdatedAt])

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_22rem] xl:grid-cols-[minmax(0,1fr)_26rem]">
      <div className="min-w-0 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
          <h1 className="text-2xl font-bold">{t('nav.news')}</h1>
          {d?.last_crawled && <FreshPill at={d.last_crawled} />}
        </div>

        <div className="grid grid-cols-2 gap-1.5 rounded-2xl p-1.5" role="tablist"
             aria-label={t('news.portion')} style={{ background: 'var(--surface-2)' }}>
          {(['area', 'national'] as const).map((value) => {
            const on = portion === value
            return (
              <button key={value} type="button" role="tab" aria-selected={on}
                      onClick={() => setPortion(value)}
                      className="flex min-h-14 items-center justify-center gap-2 rounded-xl px-3 text-[1.0625rem] font-bold transition-colors"
                      style={on
                        ? { background: 'var(--div-a3)', color: '#fff',
                            boxShadow: '0 2px 6px rgb(0 0 0 / 0.2)' }
                        : { color: 'var(--text-secondary)' }}>
                {value === 'area'
                  ? <House aria-hidden size={22} strokeWidth={2.25} />
                  : <Landmark aria-hidden size={22} strokeWidth={2.25} />}
                {value === 'area' ? t('news.portionArea') : t('news.portionNational')}
              </button>
            )
          })}
        </div>

        {brief.isLoading && <Loading />}
        {brief.isError && !d && <ErrorState error={brief.error} onRetry={() => void brief.refetch()} />}

        {d && portion === 'area' && d.sections.map((section) => {
          const title = section.kind === 'ac' ? t('news.briefArea', { place: acName }) : t('news.briefState')
          return (
            <section key={section.kind} className="space-y-3" aria-label={title}>
              <BriefCard brief={section.brief} title={title}
                         accent={section.kind === 'ac' ? 'var(--div-a3)' : 'var(--div-a4)'}
                         first={section.kind === 'ac' ? FIRST_POINTS : 2} />
              <StoryList stories={section.stories}
                         heading={section.kind === 'ac' ? t('news.stories') : t('news.stateStories')} />
            </section>
          )
        })}

        {d && portion === 'national' && d.sections.map((section) => {
          // Parliament first, in a block of its own; then the rest of the country.
          const points = section.brief?.points ?? []
          const house = points.filter((p) => p.topic === 'parliament')
          const rest = points.filter((p) => p.topic !== 'parliament')
          return (
            <section key={section.kind} className="space-y-3" aria-label={t('news.briefNational')}>
              {section.brief && house.length > 0 && rest.length > 0 ? (
                <>
                  <BriefCard brief={{ ...section.brief, points: house }}
                             title={t('news.briefParliament')} accent="var(--div-b3)" first={FIRST_POINTS} />
                  <BriefCard brief={{ ...section.brief, points: rest }}
                             title={t('news.briefCountry')} accent="var(--div-b4)" first={2} />
                </>
              ) : (
                <BriefCard brief={section.brief} title={t('news.briefNational')}
                           accent="var(--div-b3)" first={FIRST_POINTS} />
              )}
              <StoryList stories={section.stories} heading={t('news.stories')} />
            </section>
          )
        })}

        <SearchAll ac={ac} portion={portion} />
      </div>

      <aside className="min-w-0 lg:sticky lg:top-20 lg:max-h-[calc(100vh-6rem)] lg:self-start lg:overflow-y-auto">
        <MediaPulse ac={ac} scope={portion === 'national' ? 'national' : 'ac'} layout="sidebar" />
      </aside>
    </div>
  )
}

/** "Updated 2 hours ago", with a green dot while fresh, grey once a day old. */
function FreshPill({ at }: { at: string }) {
  const { t, i18n } = useTranslation()
  const fresh = Date.now() - new Date(at).getTime() < 24 * 3600 * 1000
  return (
    <span className="news-meta inline-flex items-center gap-1.5 rounded-full px-3 py-1 font-medium"
          style={{ background: 'var(--surface-2)', color: 'var(--text-secondary)' }}>
      <span aria-hidden className="h-2 w-2 rounded-full"
            style={{ background: fresh ? 'var(--status-good)' : 'var(--text-muted)' }} />
      {t('news.updated', { when: ago(at, i18n.language) })}
    </span>
  )
}

function TopicBadge({ topic, size = 'lg' }: { topic: string; size?: 'lg' | 'sm' }) {
  const { t } = useTranslation()
  const Icon = topicIcon(topic)
  const big = size === 'lg'
  return (
    <span className={`flex shrink-0 items-center justify-center rounded-2xl ${big ? 'h-12 w-12' : 'h-10 w-10'}`}
          style={{ background: topicWash(topic), color: topicColor(topic) }}
          role="img" aria-label={t(`news.topic.${topic}`, { defaultValue: topic })}>
      <Icon aria-hidden size={big ? 26 : 21} strokeWidth={2} />
    </span>
  )
}

/** The topic as icon and word together: [drop] Water. */
function TopicPill({ topic }: { topic: string }) {
  const { t } = useTranslation()
  const Icon = topicIcon(topic)
  return (
    <span className="news-meta inline-flex items-center gap-1.5 rounded-full py-1 pl-2.5 pr-3 font-semibold"
          style={{ background: topicWash(topic), color: 'var(--text-primary)' }}>
      <Icon aria-hidden size={18} strokeWidth={2.25} style={{ color: topicColor(topic) }} />
      {t(`news.topic.${topic}`, { defaultValue: topic })}
    </span>
  )
}

export function BriefCard({ title, brief, accent, first }:
  { title: string; brief: Brief | null; accent: string; first: number }) {
  const { t, i18n } = useTranslation()
  const hi = i18n.language === 'hi'
  const speech = useSpeech()
  const [all, setAll] = useState(false)

  if (!brief) {
    return (
      <article className="card px-4 py-3" style={{ borderTop: `4px solid ${accent}` }}>
        <h2 className="text-[1.375rem] font-bold leading-tight">{title}</h2>
        <p className="news-copy news-body mt-1.5" style={{ color: 'var(--text-muted)' }}>{t('news.noBrief')}</p>
      </article>
    )
  }
  const points = all ? brief.points : brief.points.slice(0, first)
  const text = (p: Point) => [pick(hi, p.headline_hi, p.headline_en), pick(hi, p.why_hi, p.why_en)]
    .filter(Boolean).join('. ')
  const listenAll = () => (speech.speaking ? speech.stop()
    // Ends by saying the news is over, so a listener knows it has finished.
    : speech.speak([title, ...brief.points.map(text), t('news.newsOver')], hi ? 'hi' : 'en'))

  return (
    <article className="card overflow-hidden" style={{ borderTop: `4px solid ${accent}` }}>
      <header className="space-y-2 px-4 pb-3 pt-4">
        <h2 className="text-[1.375rem] font-bold leading-tight">{title}</h2>
        <div className="news-meta flex flex-wrap items-center gap-x-2 gap-y-1"
             style={{ color: 'var(--text-muted)' }}>
          <span>{t('news.briefStamp', { when: ago(brief.generated_at, i18n.language), n: brief.item_count })}</span>
        </div>
        {speech.supported && (
          <button type="button" onClick={listenAll} aria-pressed={speech.speaking}
                  className="btn news-action min-h-12 w-full justify-center rounded-xl font-semibold sm:w-auto sm:px-5"
                  style={{ borderColor: accent, color: accent }}>
            {speech.speaking
              ? <Square aria-hidden size={18} strokeWidth={2.5} fill="currentColor" />
              : <Volume2 aria-hidden size={22} strokeWidth={2.25} />}
            {speech.speaking ? t('news.stop') : t('news.listenAll')}
          </button>
        )}
      </header>

      <ol>
        {points.map((p, i) => (
          <PointRow key={i} point={p} index={i} accent={accent} speech={speech} text={text(p)} />
        ))}
      </ol>

      {brief.points.length > first && (
        <button type="button" onClick={() => setAll(!all)}
                className="news-action min-h-14 w-full border-t font-bold"
                style={{ borderColor: 'var(--gridline)', color: accent }}>
          {all ? t('news.showLess') : t('news.morePoints', { count: brief.points.length - first })}
        </button>
      )}
    </article>
  )
}

function PointRow({ point, index, accent, speech, text }:
  { point: Point; index: number; accent: string; speech: ReturnType<typeof useSpeech>; text: string }) {
  const { t, i18n } = useTranslation()
  const hi = i18n.language === 'hi'
  const [open, setOpen] = useState(false)
  const sources = point.sources ?? []
  const firstSource = sources[0]?.source
  const headline = pick(hi, point.headline_hi, point.headline_en) ?? ''
  const why = pick(hi, point.why_hi, point.why_en)

  const share = async () => {
    const link = sources[0]?.url ?? ''
    const message = [headline, why].filter(Boolean).join('\n\n')
    if (typeof navigator.share === 'function') {
      try {
        await navigator.share({ title: headline, text: message, url: link || undefined })
      } catch {
        // the reader closed the share sheet
      }
      return
    }
    const body = [message, link].filter(Boolean).join('\n\n')
    window.open(`https://wa.me/?text=${encodeURIComponent(body)}`, '_blank', 'noopener,noreferrer')
  }

  return (
    <li className="border-t px-4 py-4" style={{ borderColor: 'var(--gridline)' }}>
      <div className="flex items-center gap-2">
        <span aria-hidden
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-base font-bold text-white"
              style={{ background: accent }}>
          {index + 1}
        </span>
        <TopicPill topic={point.topic ?? 'other'} />
      </div>
      <p className="news-headline mt-2.5 font-bold">{headline}</p>
      {why && (
        <p className="news-copy news-body mt-2 rounded-xl px-3 py-2"
           style={{ background: 'var(--surface-2)', color: 'var(--text-secondary)' }}>
          <span className="font-bold" style={{ color: 'var(--text-primary)' }}>
            <Lightbulb aria-hidden size={18} strokeWidth={2.25} className="mr-1 inline-block align-[-3px]"
                       style={{ color: 'var(--status-warn, #d4a017)' }} />
            {t('news.whyLabel')}{' '}
          </span>
          {why}
        </p>
      )}
      {firstSource && (
        <p className="news-meta mt-2 flex items-center gap-1.5" style={{ color: 'var(--text-muted)' }}>
          <Newspaper aria-hidden size={16} strokeWidth={2} />
          {firstSource}
          {sources.length > 1 && ` ${t('news.andMore', { count: sources.length - 1 })}`}
        </p>
      )}

      <div className="mt-3 grid grid-cols-3 gap-2">
        <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
                disabled={!sources.length}
                className="btn news-action min-h-12 flex-col justify-center gap-0.5 rounded-xl px-1 py-1 font-semibold leading-tight">
          <FileText aria-hidden size={20} strokeWidth={2} />{t('news.sourcesCount', { count: sources.length })}
        </button>
        {speech.supported ? (
          <button type="button" onClick={() => speech.speak([text], hi ? 'hi' : 'en')}
                  className="btn news-action min-h-12 flex-col justify-center gap-0.5 rounded-xl px-1 py-1 font-semibold leading-tight">
            <Volume2 aria-hidden size={20} strokeWidth={2} />{t('news.listen')}
          </button>
        ) : <span />}
        <button type="button" onClick={() => void share()}
                className="btn news-action min-h-12 flex-col justify-center gap-0.5 rounded-xl px-1 py-1 font-semibold leading-tight">
          <Share2 aria-hidden size={20} strokeWidth={2} />{t('news.share')}
        </button>
      </div>

      {open && sources.length > 0 && (
        <ul className="mt-2 space-y-1 rounded-xl p-2" style={{ background: 'var(--surface-2)' }}>
          {sources.map((s) => (
            <li key={s.news_id}>
              <a href={s.url} target="_blank" rel="noopener noreferrer"
                 className="news-copy news-body block rounded-lg px-2 py-2 underline-offset-2 hover:underline">
                {s.title}
                <span className="news-meta block" style={{ color: 'var(--text-muted)' }}>
                  {s.source} · {dateShort(s.published, i18n.language)}
                </span>
              </a>
            </li>
          ))}
        </ul>
      )}
    </li>
  )
}

const PER_TOPIC = 2

/** The topic a story is filed under on this page. */
const storyTopic = (s: Story) =>
  topicOfIssues(s.issues, s.scope === 'national', s.parties, s.title)

/**
 * The stories sorted into topics. A row of chips picks one topic (or All);
 * under All each topic shows its newest two, with a button for the rest.
 * Biggest topic first, so what the press talks about most comes first.
 */
function StoryList({ stories, heading }: { stories: Story[]; heading: string }) {
  const { t } = useTranslation()
  const [picked, setPicked] = useState<string>('all')
  const groups = useMemo(() => {
    const by = new Map<string, Story[]>()
    for (const s of stories) {
      const topic = storyTopic(s)
      by.set(topic, [...(by.get(topic) ?? []), s])
    }
    return [...by.entries()]
      .map(([topic, items]) => ({ topic, items }))
      // biggest first; "other" always last
      .sort((a, b) => Number(a.topic === 'other') - Number(b.topic === 'other')
                      || b.items.length - a.items.length)
  }, [stories])
  if (!stories.length) {
    return <p className="news-body px-1" style={{ color: 'var(--text-muted)' }}>{t('news.noStories')}</p>
  }
  const current = picked === 'all' ? null : groups.find((g) => g.topic === picked) ?? null
  const shown = current ? [current] : groups

  return (
    <div className="card overflow-hidden">
      <h3 className="px-4 pt-4 text-lg font-bold">{heading}</h3>
      {groups.length > 1 && (
        <div className="-mb-1 flex gap-2 overflow-x-auto px-4 pb-1 pt-3 [scrollbar-width:none]"
             role="group" aria-label={t('news.byTopic')}>
          <Chip on={!current} onClick={() => setPicked('all')}>
            {t('news.allTopics', { count: stories.length })}
          </Chip>
          {groups.map((g) => {
            const Icon = topicIcon(g.topic)
            return (
              <Chip key={g.topic} on={current?.topic === g.topic} onClick={() => setPicked(g.topic)}>
                <Icon aria-hidden size={16} strokeWidth={2.25} />
                {t(`news.topic.${g.topic}`, { defaultValue: g.topic })} {g.items.length}
              </Chip>
            )
          })}
        </div>
      )}
      {shown.map((g) => {
        const items = current ? g.items : g.items.slice(0, PER_TOPIC)
        return (
          <section key={g.topic} className="mt-3 border-t first:mt-2"
                   style={{ borderColor: 'var(--gridline)' }}>
            <div className="flex items-center gap-2 px-4 pt-3">
              <TopicBadge topic={g.topic} size="sm" />
              <h4 className="text-base font-bold">
                {t(`news.topic.${g.topic}`, { defaultValue: g.topic })}
              </h4>
              <span className="news-meta" style={{ color: 'var(--text-muted)' }}>({g.items.length})</span>
            </div>
            <ul>{items.map((s) => <StoryRow key={s.news_id} story={s} icon={false} />)}</ul>
            {!current && g.items.length > PER_TOPIC && (
              <button type="button" onClick={() => setPicked(g.topic)}
                      className="news-action min-h-12 w-full font-bold"
                      style={{ color: topicColor(g.topic) === 'var(--text-secondary)'
                        ? 'var(--div-a3)' : topicColor(g.topic) }}>
                {t('news.showAll', { count: g.items.length })}
              </button>
            )}
          </section>
        )
      })}
      {current && (
        <button type="button" onClick={() => setPicked('all')}
                className="news-action min-h-14 w-full border-t font-bold"
                style={{ borderColor: 'var(--gridline)', color: 'var(--div-a3)' }}>
          {t('news.backToAll')}
        </button>
      )}
    </div>
  )
}

function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" onClick={onClick} aria-pressed={on}
            className="news-meta inline-flex min-h-10 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-3.5 font-semibold"
            style={on ? { background: 'var(--div-a3)', borderColor: 'var(--div-a3)', color: '#fff' }
                      : { borderColor: 'var(--gridline)', color: 'var(--text-secondary)' }}>
      {children}
    </button>
  )
}

export function StoryRow({ story, icon = true }: { story: Story; icon?: boolean }) {
  const { t, i18n } = useTranslation()
  const hi = i18n.language === 'hi'
  const issueLabel = useIssueLabel()
  const national = story.scope === 'national'
  const summary = pick(hi, story.summary_hi, story.summary_en)
  const parties = (story.parties ?? []).slice(0, 2)
  // The issue list is Jharkhand's local issues; on national news it misleads
  // (a delimitation bill is not "voter list / SIR"), so national items carry none.
  const issue = national ? undefined : (story.issues ?? []).find((i) => i !== 'other')
  const age = daysOld(story.published)
  return (
    <li className="border-t first:border-t-0" style={{ borderColor: 'var(--gridline)',
                                                       opacity: age === 2 ? 0.85 : 1 }}>
      <a href={story.url} target="_blank" rel="noopener noreferrer"
         className="flex gap-3 px-4 py-3.5 hover:bg-[var(--surface-2)]">
        {icon && <TopicBadge topic={storyTopic(story)} size="sm" />}
        <div className="min-w-0 flex-1">
          <p className="news-copy news-body font-semibold">
            {age === 0 && (
              <span className="mr-1.5 inline-block rounded px-1.5 align-middle text-xs font-bold text-white"
                    style={{ background: 'var(--div-b3)' }}>
                {t('news.new')}
              </span>
            )}
            {story.title}
          </p>
          {summary && (
            <p className="news-copy mt-1 line-clamp-2 text-[0.9375rem]" style={{ color: 'var(--text-secondary)' }}>
              {summary}
            </p>
          )}
          <div className="news-meta mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1"
               style={{ color: 'var(--text-muted)' }}>
            <span className="inline-flex items-center gap-1">
              <Newspaper aria-hidden size={14} strokeWidth={2} />{story.source}
            </span>
            <span>· {dayLabel(story.published, t, i18n.language)}</span>
            {typeof story.similarity === 'number'
              && <span>· {t('news.match', { pct: (story.similarity * 100).toFixed(0) })}</span>}
            {parties.map((p) => <PartyChip key={p} abbr={p} />)}
            {/* inside a topic group the heading already says it */}
            {issue && icon && <span className="chip">{issueLabel(issue)}</span>}
          </div>
        </div>
      </a>
    </li>
  )
}

/** Every item, searchable - folded away, because most readers never need it. */
function SearchAll({ ac, portion }: { ac: AcState; portion: Portion }) {
  const { t } = useTranslation()
  const issueLabel = useIssueLabel()
  const [open, setOpen] = useState(false)
  const [scope, setScope] = useState<Kind>('ac')
  const [q, setQ] = useState('')
  const [submitted, setSubmitted] = useState('')
  const [issue, setIssue] = useState('')
  const [party, setParty] = useState('')
  const effectiveScope: Kind = portion === 'national' ? 'national' : scope === 'national' ? 'ac' : scope

  const list = useQuery<{ rows: Story[]; issues: string[] }>({
    queryKey: ['news', ac.acNumber, effectiveScope, submitted, issue, party],
    enabled: open && ac.acNumber !== null,
    queryFn: () => {
      const params = new URLSearchParams({ scope: effectiveScope, sort: 'date', days: '30' })
      if (submitted) params.set('q', submitted)
      if (issue) params.set('issue', issue)
      if (party) params.set('party', party)
      return api.get(ac.path(`/news?${params.toString()}`))
    },
  })
  const rows = list.data?.rows ?? []

  return (
    <details className="card" open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary className="news-action flex min-h-14 cursor-pointer select-none items-center gap-2 px-4 font-semibold">
        <Search aria-hidden size={20} strokeWidth={2.25} />{t('news.searchAll')}
      </summary>
      <div className="space-y-2 px-4 pb-4">
        <form className="flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center"
              onSubmit={(e) => { e.preventDefault(); setSubmitted(q.trim()) }}>
          {portion === 'area' && (
            <select className="field min-h-12 sm:min-h-0" value={effectiveScope}
                    aria-label={t('news.scope')}
                    onChange={(e) => setScope(e.target.value as Kind)}>
              <option value="ac">{t('news.scopeAc')}</option>
              <option value="state">{t('news.jharkhand')}</option>
            </select>
          )}
          <input className="field min-h-12 flex-1 sm:min-h-0" value={q} placeholder={t('common.search')}
                 aria-label={t('common.search')} onChange={(e) => setQ(e.target.value)} />
          <select className="field min-h-12 sm:min-h-0" value={party} aria-label={t('news.party')}
                  onChange={(e) => setParty(e.target.value)}>
            <option value="">{t('news.allParties')}</option>
            {['JMM', 'BJP', 'INC', 'AJSU', 'JLKM', 'RJD', 'CPIML'].map((p) => (
              <option key={p} value={p}>{p}</option>
            ))}
          </select>
          <select className="field min-h-12 sm:min-h-0" value={issue} aria-label={t('news.issueLabel')}
                  onChange={(e) => setIssue(e.target.value)}>
            <option value="">{t('news.allIssues')}</option>
            {(list.data?.issues ?? []).map((i) => <option key={i} value={i}>{issueLabel(i)}</option>)}
          </select>
          <button className="btn btn-primary min-h-12 justify-center sm:min-h-0">{t('common.search')}</button>
        </form>
        {list.isLoading && <Loading />}
        {list.isError && <ErrorState error={list.error} onRetry={() => void list.refetch()} />}
        {list.data && !rows.length && <Empty hint={t('news.empty')} />}
        {rows.length > 0 && <ul>{rows.map((s) => <StoryRow key={s.news_id} story={s} />)}</ul>}
      </div>
    </details>
  )
}
