import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useQueryClient } from '@tanstack/react-query'

import { ApiError, login } from '../lib/api'

/** The one place a password is asked for. Everything else on the site is public
 *  and read-only; signing in here unlocks the admin pages and every write. */
export default function AdminLogin() {
  const { t } = useTranslation()
  const client = useQueryClient()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await login(username.trim(), password)
      // The session changed: every cached answer was fetched as the public.
      await client.invalidateQueries()
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e))
      setPassword('')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card mx-auto max-w-sm space-y-3">
      <h1 className="text-base font-semibold">{t('adminLogin.title')}</h1>
      <p className="text-sm" style={{ color: 'var(--text-secondary)' }}>{t('adminLogin.explain')}</p>
      <form onSubmit={submit} className="space-y-3">
        <label className="block text-sm">
          {t('adminLogin.username')}
          <input className="input mt-1 w-full" name="username" autoComplete="username" required
                 value={username} onChange={(e) => setUsername(e.target.value)} />
        </label>
        <label className="block text-sm">
          {t('adminLogin.password')}
          <input className="input mt-1 w-full" name="password" type="password" required
                 autoComplete="current-password"
                 value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        {error && <p role="alert" className="text-sm" style={{ color: 'var(--status-critical)' }}>{error}</p>}
        <div className="flex items-center gap-3">
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? t('adminLogin.signingIn') : t('adminLogin.submit')}
          </button>
          <Link to="/" className="text-sm underline">{t('adminLogin.back')}</Link>
        </div>
      </form>
    </section>
  )
}
