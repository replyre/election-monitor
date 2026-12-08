import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Newspaper } from 'lucide-react'

/**
 * A button that floats at the bottom right of the dashboard and opens News:
 * the news is what people come back for, so it is one thumb-tap away however
 * far down the page they are. Icon and word together, in the app's blue,
 * 56px tall (above the 48px touch minimum), clear of the phone's home bar.
 */
export default function NewsFab() {
  const { t } = useTranslation()
  return (
    <Link to="/news"
          className="fixed z-40 inline-flex h-14 items-center gap-2 rounded-full pl-4 pr-5 text-base font-bold text-white shadow-lg transition-transform hover:scale-105 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 active:scale-95"
          style={{ background: 'var(--div-a3)', right: 'max(1rem, env(safe-area-inset-right))',
                   bottom: 'max(1rem, env(safe-area-inset-bottom))',
                   boxShadow: '0 6px 16px rgb(0 0 0 / 0.28)' }}>
      <Newspaper aria-hidden size={24} strokeWidth={2.25} />
      {t('nav.news')}
    </Link>
  )
}
