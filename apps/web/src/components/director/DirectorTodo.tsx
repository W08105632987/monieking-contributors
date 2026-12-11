import { useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { AnimatePresence, motion, useReducedMotion, type Variants } from 'framer-motion'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { BellRing, Banknote, Check, ChevronRight, HeartHandshake, ListChecks, ShieldCheck, UserCog, Users, Wrench, X, type LucideIcon } from 'lucide-react'
import { api } from '@/lib/api'
import { EASE_IN, EASE_OUT } from '@/lib/motion'
import { cn } from '@/lib/utils'
import { useAuthStore } from '@/store/auth.store'
import { ageText, arrivals, countsOf, firstName, greeting, newlyAdded, type TodoItem, type TodoPayload } from '@/lib/directorTodo'

const ICONS: Record<string, LucideIcon> = { money: Banknote, approvals: ShieldCheck, cooperative: HeartHandshake, groups: Users, people: UserCog, system: BellRing, setup: Wrench }
const BAR: Record<TodoItem['urgency'], string> = { high: 'bg-red-500', medium: 'bg-amber-400', low: 'bg-green-500' }
const FLAG = 'monieking:director-todo-shown'

/** A number that counts up to its value instead of jumping. */
function CountUp({ value, still }: { value: number; still: boolean }) {
  const [shown, setShown] = useState(still ? value : 0)
  const from = useRef(0)
  useEffect(() => {
    if (still) { setShown(value); return }
    const start = performance.now(), a = from.current, dur = 700
    let raf = 0
    const tick = (t: number) => {
      const p = Math.min(1, (t - start) / dur)
      setShown(Math.round(a + (value - a) * (1 - Math.pow(1 - p, 3))))
      if (p < 1) raf = requestAnimationFrame(tick); else from.current = value
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [value, still])
  return <>{shown}</>
}

/** The ring in the header: how much of the list is urgent. */
function Ring({ urgent, total, still }: { urgent: number; total: number; still: boolean }) {
  const r = 26, c = 2 * Math.PI * r, frac = total ? Math.min(1, urgent / total) : 0
  return (
    <svg width="64" height="64" viewBox="0 0 64 64" className="-rotate-90" aria-hidden>
      <circle cx="32" cy="32" r={r} fill="none" stroke="rgba(255,255,255,.18)" strokeWidth="6" />
      <motion.circle cx="32" cy="32" r={r} fill="none" stroke="#fbbf24" strokeWidth="6" strokeLinecap="round" strokeDasharray={c}
        initial={{ strokeDashoffset: still ? c * (1 - frac) : c }} animate={{ strokeDashoffset: c * (1 - frac) }} transition={{ duration: 0.9, ease: EASE_OUT, delay: 0.25 }} />
    </svg>
  )
}

const list: Variants = { show: { transition: { staggerChildren: 0.035, delayChildren: 0.08 } } }
const row: Variants = { hidden: { opacity: 0, y: 14 }, show: { opacity: 1, y: 0, transition: { duration: 0.32, ease: EASE_OUT } }, gone: { opacity: 0, x: 60, transition: { duration: 0.26, ease: EASE_IN } } }

export function DirectorTodo() {
  const user = useAuthStore(s => s.user)
  const isAuthenticated = useAuthStore(s => s.isAuthenticated)
  const enabled = isAuthenticated && user?.role === 'director'
  const calm = !!useReducedMotion()
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const qc = useQueryClient()

  const { data } = useQuery({
    queryKey: ['director-todo'],
    queryFn: async () => (await api.get<TodoPayload>('/director-todo')).data,
    enabled, refetchInterval: 20_000, refetchOnWindowFocus: true, staleTime: 5_000,
  })

  const [open, setOpen] = useState(false)
  const [fresh, setFresh] = useState<string[]>([])
  const [bump, setBump] = useState(0)
  const [toast, setToast] = useState<number>(0)
  const [clear, setClear] = useState(false)
  const prev = useRef<Record<string, number> | null>(null)
  const clearTimer = useRef<number>()

  const items = data?.items ?? []
  const total = data?.total ?? 0
  const urgent = data?.urgent ?? 0

  // Pops up once per login; a later sign-in shows it again.
  useEffect(() => {
    if (!isAuthenticated) { sessionStorage.removeItem(FLAG); setOpen(false); prev.current = null; return }
    if (data && !sessionStorage.getItem(FLAG)) {
      sessionStorage.setItem(FLAG, '1')
      if (data.total > 0) setOpen(true)
    }
  }, [isAuthenticated, data])

  // New work arriving while signed in: badge number grows, the orb wiggles, a little "+N new" appears.
  useEffect(() => {
    if (!data) return
    const added = newlyAdded(prev.current, data.items)
    const n = arrivals(prev.current, data.items)
    if (added.length) { setFresh(f => Array.from(new Set([...f, ...added]))); if (!open) { setBump(b => b + 1); setToast(n); window.setTimeout(() => setToast(0), 4200) } }
    if (prev.current && Object.keys(prev.current).length && data.total === 0) { setClear(true); window.clearTimeout(clearTimer.current); clearTimer.current = window.setTimeout(() => setClear(false), 3500); if (open) window.setTimeout(() => setOpen(false), 1800) }
    prev.current = countsOf(data.items)
  }, [data]) // eslint-disable-line react-hooks/exhaustive-deps

  // Whatever the director does elsewhere should drop off the list straight away.
  useEffect(() => { if (enabled) qc.invalidateQueries({ queryKey: ['director-todo'] }) }, [pathname, enabled, qc])
  useEffect(() => {
    if (!enabled) return
    let t: number | undefined
    return qc.getMutationCache().subscribe(e => {
      if (e.type === 'updated' && e.mutation?.state.status === 'success') { window.clearTimeout(t); t = window.setTimeout(() => qc.invalidateQueries({ queryKey: ['director-todo'] }), 600) }
    })
  }, [enabled, qc])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    window.addEventListener('keydown', onKey)
    return () => { window.removeEventListener('keydown', onKey); document.body.style.overflow = prevOverflow }
  }, [open])
  useEffect(() => { if (!open) setFresh([]) }, [open])

  const grouped = useMemo(() => items, [items])
  if (!enabled || !data) return null

  const collapse = () => setOpen(false)
  const go = (href: string) => { collapse(); navigate(href) }
  const showOrb = !open && (total > 0 || clear)

  return (
    <>
      <AnimatePresence>
        {open && (
          <motion.div key="dim" className="fixed inset-0 z-[70] bg-black/55" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.25 }} onClick={collapse} aria-hidden />
        )}
        {open && (
          <motion.section key="panel" role="dialog" aria-modal="true" aria-label="Your to-do list"
            className="fixed bottom-0 left-0 right-0 z-[71] mx-auto flex max-h-[88dvh] w-full max-w-md flex-col overflow-hidden rounded-t-[28px] bg-white shadow-2xl dark:bg-night-800 md:bottom-6 md:right-6 md:left-auto md:mx-0 md:rounded-[28px]"
            style={{ willChange: 'transform, opacity' }}
            // A short slide-and-fade. The old grow-from-a-dot effect scaled a large, rounded, shadowed panel from 6% every
            // frame, which is what made it stutter on phones.
            initial={calm ? { opacity: 0 } : { y: 36, opacity: 0 }}
            animate={calm ? { opacity: 1 } : { y: 0, opacity: 1, transition: { duration: 0.3, ease: EASE_OUT } }}
            exit={calm ? { opacity: 0 } : { y: 24, opacity: 0, transition: { duration: 0.2, ease: EASE_IN } }}>
            <div className="relative overflow-hidden bg-gradient-to-br from-green-950 via-green-900 to-green-700 px-5 pb-5 pt-5 text-white">
              <div aria-hidden className="pointer-events-none absolute -right-10 -top-10 h-40 w-40 rounded-full" style={{ background: 'radial-gradient(circle, rgba(251,191,36,.22), rgba(251,191,36,0) 70%)' }} />
              <button onClick={collapse} aria-label="Collapse to-do list" className="absolute right-3 top-3 flex h-9 w-9 items-center justify-center rounded-full bg-white/10 active:scale-90"><X className="h-4 w-4" /></button>
              <p className="text-[11px] font-bold uppercase tracking-widest text-amber-300">{greeting()}, {firstName(user?.full_name)}</p>
              <div className="mt-2 flex items-center gap-4">
                <div className="relative flex h-16 w-16 items-center justify-center">
                  <Ring urgent={urgent} total={total} still={calm} />
                  <span className="absolute text-xl font-black tabular-nums"><CountUp value={total} still={calm} /></span>
                </div>
                <div>
                  <p className="text-lg font-extrabold leading-tight">{total === 0 ? 'You are all caught up' : total === 1 ? '1 thing needs you' : `${total} things need you`}</p>
                  <p className="mt-0.5 text-xs text-green-100/80">{total === 0 ? 'Nothing is waiting for you right now.' : urgent ? `${urgent} urgent. Most urgent first.` : 'None are urgent.'}</p>
                </div>
              </div>
            </div>

            <div className="flex-1 overflow-y-auto overscroll-contain px-3 pb-3 pt-3">
              {total === 0 ? (
                <motion.div className="flex flex-col items-center py-10" initial={{ opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }} transition={{ duration: 0.4, ease: EASE_OUT }}>
                  <svg width="72" height="72" viewBox="0 0 72 72" aria-hidden><circle cx="36" cy="36" r="32" fill="#dcfce7" /><motion.path d="M22 37l10 10 18-21" fill="none" stroke="#15803d" strokeWidth="6" strokeLinecap="round" strokeLinejoin="round" initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.6, delay: 0.2 }} /></svg>
                  <p className="mt-3 text-sm font-bold text-green-900 dark:text-white">Nothing is waiting for you</p>
                </motion.div>
              ) : (
                <motion.ul variants={list} initial="hidden" animate="show" className="space-y-2">
                  <AnimatePresence initial={false} mode="popLayout">
                    {grouped.map(it => {
                      const Icon = ICONS[it.group] ?? ListChecks
                      const isNew = fresh.includes(it.key)
                      return (
                        <motion.li key={it.key} layout={calm ? false : 'position'} variants={row} initial="hidden" animate="show" exit="gone">
                          <button onClick={() => go(it.href)} className="group relative flex w-full items-center gap-3 overflow-hidden rounded-2xl border border-green-100 bg-white p-3 pl-4 text-left shadow-sm transition-transform active:scale-[0.985] dark:border-night-500 dark:bg-night-700">
                            <span className={cn('absolute inset-y-0 left-0 w-1.5', BAR[it.urgency])} />
                            <span className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-xl bg-green-50 text-green-700 dark:bg-night-600 dark:text-night-100"><Icon className="h-5 w-5" /></span>
                            <span className="min-w-0 flex-1">
                              <span className="flex items-center gap-1.5">
                                <span className="text-sm font-extrabold leading-snug text-green-950 dark:text-white">{it.title}</span>
                                {isNew && <motion.span initial={{ scale: 0 }} animate={{ scale: 1 }} className="rounded-full bg-amber-400 px-1.5 py-px text-[9px] font-black uppercase text-green-950">New</motion.span>}
                              </span>
                              <span className="mt-0.5 line-clamp-2 block text-[11px] leading-snug text-green-600 dark:text-night-200">{it.detail}</span>
                              <span className="mt-1 flex items-center gap-2 text-[10px] font-semibold text-green-500 dark:text-night-300">
                                <span>{it.group_label}</span>{it.oldest_at && <span>· {ageText(it.oldest_at)}</span>}
                              </span>
                            </span>
                            <span className={cn('flex h-8 min-w-8 flex-shrink-0 items-center justify-center rounded-full px-2 text-sm font-black tabular-nums', it.urgency === 'high' ? 'bg-red-50 text-red-600 dark:bg-red-950/50 dark:text-red-300' : 'bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300')}>{it.count}</span>
                            <ChevronRight className="h-4 w-4 flex-shrink-0 text-green-300 transition-transform group-active:translate-x-0.5 dark:text-night-300" />
                          </button>
                        </motion.li>
                      )
                    })}
                  </AnimatePresence>
                </motion.ul>
              )}
            </div>

            <div className="border-t border-green-100 bg-white px-4 py-3 dark:border-night-500 dark:bg-night-800" style={{ paddingBottom: 'max(0.75rem, env(safe-area-inset-bottom))' }}>
              <button onClick={collapse} className="w-full rounded-2xl bg-green-900 py-3 text-sm font-extrabold text-white active:scale-[0.98] dark:bg-night-100 dark:text-night-900">
                {total === 0 ? 'Close' : 'Collapse, I will come back to it'}
              </button>
            </div>
          </motion.section>
        )}
      </AnimatePresence>

      <AnimatePresence>
        {showOrb && (
          <div className="pointer-events-none fixed right-4 z-[55]" style={{ bottom: 'calc(var(--bottom-nav-height, 72px) + 14px + env(safe-area-inset-bottom, 0px))' }}>
            <AnimatePresence>
              {toast > 0 && (
                <motion.div key="toast" initial={{ opacity: 0, x: 12, scale: 0.9 }} animate={{ opacity: 1, x: 0, scale: 1 }} exit={{ opacity: 0, x: 12 }} transition={{ duration: 0.25, ease: EASE_OUT }}
                  className="absolute bottom-3 right-16 whitespace-nowrap rounded-full bg-green-950 px-3 py-1.5 text-xs font-bold text-amber-300 shadow-lg">+{toast} new for you</motion.div>
              )}
            </AnimatePresence>
            <motion.button key="orb" onClick={() => setOpen(true)} aria-label={total ? `${total} things need you. Open to-do list` : 'All caught up'}
              className="pointer-events-auto relative flex h-14 w-14 items-center justify-center rounded-full bg-gradient-to-br from-green-800 to-green-950 text-amber-300 shadow-xl ring-2 ring-amber-300/60"
              initial={{ scale: 0, rotate: -90 }} animate={{ scale: 1, rotate: 0 }} exit={{ scale: 0, opacity: 0 }} transition={{ type: 'spring', stiffness: 420, damping: 24 }} whileTap={{ scale: 0.9 }}>
              {!calm && urgent > 0 && <motion.span aria-hidden className="absolute inset-0 rounded-full bg-amber-300/50" animate={{ scale: [1, 1.7], opacity: [0.55, 0] }} transition={{ duration: 1.8, repeat: Infinity, ease: 'easeOut' }} />}
              <motion.span key={bump} className="relative" animate={!calm && bump ? { rotate: [0, -16, 14, -9, 6, 0] } : undefined} transition={{ duration: 0.7 }}>
                {total === 0 ? <Check className="h-6 w-6 text-green-300" /> : <ListChecks className="h-6 w-6" />}
              </motion.span>
              {total > 0 && (
                <span className="absolute -right-1 -top-1 flex h-6 min-w-6 items-center justify-center overflow-hidden rounded-full bg-red-500 px-1.5 text-[11px] font-black text-white ring-2 ring-white dark:ring-night-800">
                  <AnimatePresence mode="popLayout" initial={false}>
                    <motion.span key={total} initial={{ y: 14, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: -14, opacity: 0 }} transition={{ duration: 0.2 }}>{total > 99 ? '99+' : total}</motion.span>
                  </AnimatePresence>
                </span>
              )}
            </motion.button>
          </div>
        )}
      </AnimatePresence>
    </>
  )
}
