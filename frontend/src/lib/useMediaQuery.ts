import { useEffect, useState } from 'react'

/** Whether a CSS media query matches, kept current as the window changes.
 *  `false` where matchMedia does not exist (tests, very old browsers). */
export function useMediaQuery(query: string): boolean {
  const get = () => typeof window !== 'undefined' && typeof window.matchMedia === 'function'
    && window.matchMedia(query).matches
  const [matches, setMatches] = useState(get)
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return
    const mql = window.matchMedia(query)
    const onChange = () => setMatches(mql.matches)
    onChange()
    mql.addEventListener?.('change', onChange)
    return () => mql.removeEventListener?.('change', onChange)
  }, [query])
  return matches
}

/** Tailwind's `lg` breakpoint: a laptop, where there is room for a side column. */
export const LAPTOP = '(min-width: 1024px)'
