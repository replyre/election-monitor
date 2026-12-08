import {
  Briefcase, Construction, Droplets, Flag, GraduationCap, HandHeart, HeartPulse, Landmark,
  Megaphone, Mountain, Newspaper, Pickaxe, Route, Scale, Siren, Vote, Wheat, Zap,
  type LucideIcon,
} from 'lucide-react'

/**
 * An icon for every topic, so a reader who struggles with text still knows at
 * a glance what a point or story is about: a ballot box, a water drop,
 * Parliament. Icons from lucide-react (ISC licence): drawn as SVG, so they look
 * the same on every phone, follow the text colour, and only the ones used are
 * bundled. The word is always shown or announced beside the icon - the icon
 * helps, it never replaces the label.
 *
 * Topic keys match news/brief.py TOPICS. Stories carry the labeller's issue
 * values instead (api/routers/news.py ISSUES); `topicOfIssues` maps them.
 */

export const TOPIC_ICON: Record<string, LucideIcon> = {
  election: Vote,
  parliament: Landmark,
  party: Flag,
  protest: Megaphone,
  development: Construction,
  water: Droplets,
  roads: Route,
  electricity: Zap,
  health: HeartPulse,
  education: GraduationCap,
  jobs: Briefcase,
  farming: Wheat,
  mining: Pickaxe,
  landmark: Mountain,
  law: Siren,
  welfare: HandHeart,
  corruption: Scale,
  other: Newspaper,
}

/** Topic colour: the icon is drawn in it, over a light wash of it mixed into
 *  the page surface, so it also works in dark mode. Blue for politics and
 *  public services, red for trouble, grey for the rest. */
const BLUE = 'var(--div-a3)'
const RED = 'var(--div-b3)'
const GREY = 'var(--text-secondary)'
export const TOPIC_COLOR: Record<string, string> = {
  election: BLUE, parliament: BLUE, party: BLUE, education: BLUE, water: BLUE, welfare: BLUE,
  protest: RED, law: RED, corruption: RED, health: RED,
  development: GREY, roads: GREY, electricity: GREY, jobs: GREY, farming: GREY,
  mining: GREY, landmark: GREY, other: GREY,
}
export const topicColor = (topic: string) => TOPIC_COLOR[topic] ?? GREY
export const topicWash = (topic: string) =>
  `color-mix(in srgb, ${topicColor(topic)} 16%, var(--surface-1))`

const ISSUE_TOPIC: Record<string, string> = {
  water: 'water',
  roads: 'roads',
  electricity: 'electricity',
  health: 'health',
  education: 'education',
  'employment/migration': 'jobs',
  'mining/coal': 'mining',
  'Parasnath/Marang Buru': 'landmark',
  'law-and-order': 'law',
  'welfare-schemes': 'welfare',
  corruption: 'corruption',
  'electoral-roll/SIR': 'election',
  'candidate/organisation': 'party',
  alliance: 'party',
  other: 'other',
}

const HOUSE = /lok\s*sabha|rajya\s*sabha|parliament|speaker|लोकसभा|लोक सभा|राज्यसभा|संसद|सदन/i

/** The topic of a story from its issues. The local issue list does not
 *  describe national stories: those are Parliament when the headline names a
 *  House, else party news. A story with a party but no issue is party news. */
export function topicOfIssues(issues: string[] | null | undefined, national = false,
                              parties: string[] | null | undefined = null, title = ''): string {
  if (national) return HOUSE.test(title) ? 'parliament' : (parties ?? []).length > 0 ? 'party' : 'other'
  const first = (issues ?? []).find((i) => i !== 'other')
  if (first && ISSUE_TOPIC[first]) return ISSUE_TOPIC[first]
  return (parties ?? []).length > 0 ? 'party' : 'other'
}

export const topicIcon = (topic: string | null | undefined): LucideIcon =>
  TOPIC_ICON[topic ?? 'other'] ?? Newspaper
