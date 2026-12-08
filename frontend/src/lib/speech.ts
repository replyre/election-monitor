import { useCallback, useEffect, useState } from 'react'

/**
 * Read text aloud with the phone's own voice (the Web Speech API): for readers
 * who find reading hard, the main points can be heard instead. Nothing is
 * downloaded or sent anywhere; Android Chrome ships Hindi and English voices.
 * Where the browser has no speech support, `supported` is false and the
 * button is not shown.
 */
export function useSpeech() {
  const supported = typeof window !== 'undefined' && 'speechSynthesis' in window
    && typeof window.SpeechSynthesisUtterance === 'function'
  const [speaking, setSpeaking] = useState(false)

  const stop = useCallback(() => {
    if (!supported) return
    window.speechSynthesis.cancel()
    setSpeaking(false)
  }, [supported])

  // Leaving the page must not leave the phone talking.
  useEffect(() => stop, [stop])

  const speak = useCallback((parts: string[], lang: 'hi' | 'en') => {
    if (!supported) return
    const synth = window.speechSynthesis
    synth.cancel()
    const tag = lang === 'hi' ? 'hi-IN' : 'en-IN'
    const voice = synth.getVoices().find((v) => v.lang.replace('_', '-').startsWith(tag))
      ?? synth.getVoices().find((v) => v.lang.startsWith(lang))
    const queue = parts.map((p) => p.trim()).filter(Boolean)
    queue.forEach((text, i) => {
      const u = new SpeechSynthesisUtterance(text)
      u.lang = tag
      if (voice) u.voice = voice
      u.rate = 0.95
      if (i === queue.length - 1) {
        u.onend = () => setSpeaking(false)
        u.onerror = () => setSpeaking(false)
      }
      synth.speak(u)
    })
    setSpeaking(queue.length > 0)
  }, [supported])

  return { supported, speaking, speak, stop }
}
