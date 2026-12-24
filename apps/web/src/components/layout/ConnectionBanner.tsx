import { useCallback, useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { CloudOff, Wifi, WifiOff } from 'lucide-react'
import axios from 'axios'
import { healthUrl } from '@/lib/api'
import { queryClient } from '@/lib/queryClient'
import { EASE_OUT } from '@/lib/motion'
import { useServerHealthStore } from '@/store/serverHealth.store'
import { cn } from '@/lib/utils'

type Mode = 'offline' | 'unreachable' | 'back' | null

/**
 * One slim bar at the top, in place of a screen that blanks out:
 *  - no connection: "You're offline" (the app keeps showing what it last saved);
 *  - connected but the server will not answer: "Can't reach MonieKing", with a quiet retry in the background;
 *  - a moment after it recovers: "Back online", then it slides away.
 * It never blocks the screen or covers a button.
 */
export function ConnectionBanner() {
  const isDown = useServerHealthStore((s) => s.isDown)
  const setDown = useServerHealthStore((s) => s.setDown)
  const [online, setOnline] = useState(() => (typeof navigator === 'undefined' ? true : navigator.onLine))
  const [back, setBack] = useState(false)
  const wasBad = useRef(false)

  const mode: Mode = !online ? 'offline' : isDown ? 'unreachable' : back ? 'back' : null

  useEffect(() => {
    const on = () => setOnline(true)
    const off = () => setOnline(false)
    window.addEventListener('online', on); window.addEventListener('offline', off)
    return () => { window.removeEventListener('online', on); window.removeEventListener('offline', off) }
  }, [])

  // Remember that we were in a bad state, so "Back online" shows only after a real recovery.
  useEffect(() => {
    if (mode === 'offline' || mode === 'unreachable') { wasBad.current = true; setBack(false); return }
    if (mode === null && wasBad.current) {
      wasBad.current = false
      setBack(true)
      queryClient.invalidateQueries({ refetchType: 'active' })   // catch up with anything missed
    }
  }, [mode])

  // "Back online" is good news, not a status: it slides away by itself. (Its own timer, so nothing else can cancel it.)
  useEffect(() => {
    if (!back) return
    const t = setTimeout(() => setBack(false), 1800)
    return () => clearTimeout(t)
  }, [back])

  const probe = useCallback(async () => {
    try { await axios.get(healthUrl(), { timeout: 6000, withCredentials: false, validateStatus: () => true }); setDown(false) } catch { /* still unreachable: try again shortly */ }
  }, [setDown])

  // While the server will not answer, knock quietly every few seconds.
  useEffect(() => {
    if (!isDown || !online) return
    const t = setInterval(probe, 7000)
    return () => clearInterval(t)
  }, [isDown, online, probe])

  // The phone says it is online again: the earlier "unreachable" verdict is stale, so check at once.
  useEffect(() => { if (online && isDown) probe() }, [online]) // eslint-disable-line react-hooks/exhaustive-deps

  const look = {
    offline: { Icon: WifiOff, text: "You're offline. Showing what was saved on this phone.", cls: 'bg-slate-800 text-white' },
    unreachable: { Icon: CloudOff, text: "Can't reach MonieKing right now. Trying again…", cls: 'bg-amber-500 text-green-950' },
    back: { Icon: Wifi, text: 'Back online', cls: 'bg-green-600 text-white' },
  } as const

  return (
    <AnimatePresence>
      {mode && (
        <motion.div
          key={mode} role="status" aria-live="polite"
          initial={{ y: '-100%' }} animate={{ y: 0, transition: { duration: 0.28, ease: EASE_OUT } }} exit={{ y: '-100%', transition: { duration: 0.2 } }}
          className={cn('pointer-events-none fixed inset-x-0 top-0 z-[10060] flex items-center justify-center gap-2 px-4 pb-1.5 text-xs font-bold', look[mode].cls)}
          style={{ paddingTop: 'max(0.375rem, env(safe-area-inset-top))' }}
        >
          {(() => { const I = look[mode].Icon; return <I className="h-3.5 w-3.5 shrink-0" aria-hidden /> })()}
          <span className="truncate">{look[mode].text}</span>
        </motion.div>
      )}
    </AnimatePresence>
  )
}
