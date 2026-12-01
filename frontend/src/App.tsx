import { lazy, Suspense, useEffect } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import ErrorBoundary from './components/ErrorBoundary'
import Layout from './components/Layout'
import { ErrorState, Loading } from './components/States'
import { useAc } from './lib/ac'
import { getConfig, getMe, type AppConfig, type Me } from './lib/api'
import { useTranslation } from 'react-i18next'

// Overview is the landing page for everyone: start its (charts-heavy) chunk at
// once rather than after the config and role round trips.
const loadOverview = () => import('./pages/Overview')
void loadOverview()
const Overview = lazy(loadOverview)
const MapExplorer = lazy(() => import('./pages/MapExplorer'))
const Results = lazy(() => import('./pages/Results'))
const Voters = lazy(() => import('./pages/Voters'))
const Caste = lazy(() => import('./pages/Caste'))
const Transfer = lazy(() => import('./pages/Transfer'))
const LocalPolls = lazy(() => import('./pages/LocalPolls'))
const News = lazy(() => import('./pages/News'))
const Factors = lazy(() => import('./pages/Factors'))
const Scenario = lazy(() => import('./pages/Scenario'))
const Admin = lazy(() => import('./pages/Admin'))
const AdminLogin = lazy(() => import('./pages/AdminLogin'))
const Compare = lazy(() => import('./pages/Compare'))
const Booths = lazy(() => import('./pages/Booths'))
const CasteScatter = lazy(() => import('./pages/CasteScatter'))
const Candidates = lazy(() => import('./pages/Candidates'))
const LocalPolitics = lazy(() => import('./pages/LocalPolitics'))
const Directory = lazy(() => import('./pages/Directory'))

export default function App() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()
  const location = useLocation()

  /** Constituency list and the admin address, fetched once: they only change
   *  when the server restarts. */
  const config = useQuery<AppConfig>({
    queryKey: ['config'],
    queryFn: getConfig,
    staleTime: Infinity,
    retry: false,
  })

  // Everyone reads the site as the public viewer. An admin signs in at /admin;
  // when their token is dropped (sign-out, expiry) every cached answer was
  // fetched as them, so refetch and ask who we are again.
  useEffect(() => {
    const onUnauthorised = () => {
      void queryClient.invalidateQueries()
    }
    window.addEventListener('giridih:unauthorised', onUnauthorised)
    return () => window.removeEventListener('giridih:unauthorised', onUnauthorised)
  }, [queryClient])

  const me = useQuery<Me>({
    queryKey: ['me'],
    queryFn: getMe,
    enabled: config.isSuccess,
  })

  /** Selected constituency: ?ac= in the URL, then localStorage, then the first
   *  AC /config lists. Every page takes it so nothing can query unscoped.
   *
   *  Called before the signed-out early return, never after it: hooks must run
   *  in the same order on every render. It once sat below an early return,
   *  so signing in through the form, signing out, or any 401 changed the hook
   *  count between renders and React unmounted the whole tree - a blank page. */
  const ac = useAc(config.data)

  // /config is fetched once with retry off; on failure there is no AC list and
  // every page would wait on it forever. Say so instead.
  if (config.isError) {
    return (
      <Layout me={me.data} ac={ac}>
        <ErrorState error={new Error(t('common.configFailed'))} onRetry={() => void config.refetch()} />
      </Layout>
    )
  }

  // N14. The role-gated routes below are registered conditionally, and the
  // catch-all redirects anything unmatched to "/". So a direct navigation to
  // /admin - typing it, a bookmark, a hard refresh - arrived before `me`
  // resolved, matched nothing, and bounced to the Overview. It looked like the
  // page did not exist. Holding the route table until the role is known is
  // enough; the query is already in flight and takes one round trip.
  // Everyone but a block-scoped account, matching the API's role checks.
  const analyst = me.data?.role !== 'block'

  if (me.isLoading) {
    return (
      <Layout me={undefined} ac={ac}>
        <Loading />
      </Layout>
    )
  }

  return (
    <Layout me={me.data} ac={ac}>
      <ErrorBoundary resetKey={`${location.pathname}|${ac.acNumber}`}>
      <Suspense fallback={<Loading />}>
      {/* Keyed by AC: switching constituency remounts the page, so filters
          picked for one AC (a block, an area, an election) do not carry over
          and select nothing in the next. */}
      <Routes key={ac.acNumber ?? 'none'}>
        <Route
          path="/"
          element={<Overview ac={ac} isAdmin={me.data?.role === 'admin'}
                            seesCaste={Boolean(me.data?.sees_caste)} />}
        />
        <Route path="/map" element={<MapExplorer ac={ac} />} />
        <Route path="/booths" element={<Booths ac={ac} />} />
        <Route path="/results" element={<Results ac={ac} />} />
        <Route path="/results/:electionLabel" element={<Results ac={ac} />} />
        <Route path="/voters" element={<Voters ac={ac} />} />
        {me.data?.sees_caste && <Route path="/caste" element={<Caste ac={ac} />} />}
        {analyst && <Route path="/transfer" element={<Transfer ac={ac} />} />}
        <Route path="/directory" element={<Directory ac={ac} />} />
        <Route path="/local" element={<LocalPolls ac={ac} />} />
        <Route path="/news" element={<News ac={ac} />} />
        <Route path="/factors" element={<Factors ac={ac} />} />
        {analyst && <Route path="/scenario" element={<Scenario ac={ac} />} />}
        <Route path="/compare" element={<Compare />} />
        <Route path="/candidates" element={<Candidates ac={ac} />} />
        <Route path="/local-politics" element={<LocalPolitics ac={ac} />} />
        {me.data?.sees_caste && (
          <Route path="/caste-scatter" element={<CasteScatter ac={ac} />} />
        )}
        {/* One address for both: the sign-in form, or the admin pages once signed in. */}
        <Route path="/admin"
               element={me.data?.role === 'admin' ? <Admin ac={ac} /> : <AdminLogin />} />
        {/* The same page for everyone; only an admin's copy can change anything. */}
        <Route path="/data" element={<Admin ac={ac} readOnly={me.data?.role !== 'admin'} />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      </Suspense>
      </ErrorBoundary>
    </Layout>
  )
}
