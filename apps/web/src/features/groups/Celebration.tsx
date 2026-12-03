import { useEffect, useMemo } from 'react'
import { motion, useReducedMotion } from 'framer-motion'
import { ArrowRight, UsersRound } from 'lucide-react'
import { fireConfetti } from '@/lib/confetti'

/**
 * The "you're in" moment for Groups: a full-screen welcome with expanding rings, a drawn checkmark that pops, a burst of sparks,
 * three staggered confetti cannons, a phone buzz, and the words springing in. Used after joining a group and after creating one.
 * It waits for a tap on the button (never navigates by itself), and shows a calm static version for people who prefer reduced motion.
 */
interface Props { eyebrow: string; title: string; name?: string; body: string; cta: string; onDone: () => void }

const SPARKS = Array.from({ length: 14 }, (_, i) => {
  const a = (i / 14) * Math.PI * 2 + (i % 2 ? 0.12 : -0.08)
  const d = 92 + (i % 3) * 22
  return { x: Math.cos(a) * d, y: Math.sin(a) * d, s: 5 + (i % 4) * 2, gold: i % 3 !== 0, delay: 0.62 + (i % 5) * 0.02 }
})

export function GroupCelebration({ eyebrow, title, name, body, cta, onDone }: Props) {
  const reduce = useReducedMotion()
  useEffect(() => {
    try { navigator.vibrate?.([35, 45, 35, 45, 90]) } catch { /* not every phone buzzes */ }
    if (reduce) return
    fireConfetti({ count: 150, duration: 3200 })
    const a = setTimeout(() => fireConfetti({ count: 110, duration: 3000 }), 420)
    const b = setTimeout(() => fireConfetti({ count: 80, duration: 2600 }), 1050)
    return () => { clearTimeout(a); clearTimeout(b) }
  }, [reduce])
  const words = useMemo(() => title.split(' '), [title])
  const still = !!reduce

  return (
    <motion.div role="status" aria-live="polite" className="fixed inset-0 z-[10040] flex flex-col items-center justify-center overflow-hidden px-6 text-center text-white"
      style={{ background: 'radial-gradient(120% 90% at 50% 38%, #14532d 0%, #0b3b1f 45%, #021C0E 100%)' }}
      initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.3 }}>
      {/* slow drifting glows behind everything */}
      {!still && <>
        <motion.span className="pointer-events-none absolute -left-24 top-10 h-72 w-72 rounded-full bg-emerald-500/20 blur-3xl" animate={{ x: [0, 40, 0], y: [0, 24, 0] }} transition={{ duration: 8, repeat: Infinity, ease: 'easeInOut' }} />
        <motion.span className="pointer-events-none absolute -right-24 bottom-16 h-80 w-80 rounded-full bg-amber-400/15 blur-3xl" animate={{ x: [0, -36, 0], y: [0, -28, 0] }} transition={{ duration: 9, repeat: Infinity, ease: 'easeInOut' }} />
      </>}

      <div className="relative flex h-56 w-56 items-center justify-center">
        {/* rings that leave the badge like a ripple */}
        {!still && [0, 0.35, 0.7].map((d, i) => (
          <motion.span key={i} className="absolute h-32 w-32 rounded-full border-2 border-amber-300/70"
            initial={{ scale: 0.7, opacity: 0 }} animate={{ scale: [0.7, 2.3], opacity: [0.9, 0] }} transition={{ delay: 0.5 + d, duration: 1.5, ease: 'easeOut' }} />
        ))}
        {/* sparks */}
        {!still && SPARKS.map((p, i) => (
          <motion.span key={i} className={`absolute rounded-full ${p.gold ? 'bg-amber-300' : 'bg-emerald-300'}`} style={{ width: p.s, height: p.s }}
            initial={{ x: 0, y: 0, scale: 0, opacity: 0 }} animate={{ x: p.x, y: p.y, scale: [0, 1.2, 0], opacity: [0, 1, 0] }} transition={{ delay: p.delay, duration: 1.1, ease: 'easeOut' }} />
        ))}
        {/* the badge: a glowing disc, the ring draws itself, the tick draws itself, then everything settles with a spring */}
        <motion.div className="relative flex h-32 w-32 items-center justify-center rounded-full shadow-[0_0_60px_rgba(251,191,36,0.45)]"
          style={{ background: 'linear-gradient(145deg, #fcd34d 0%, #f59e0b 55%, #b45309 100%)' }}
          initial={still ? false : { scale: 0, rotate: -25 }} animate={{ scale: 1, rotate: 0 }} transition={{ delay: 0.15, type: 'spring', stiffness: 260, damping: 15 }}>
          <svg viewBox="0 0 96 96" className="absolute inset-0 h-full w-full">
            <motion.circle cx="48" cy="48" r="44" fill="none" stroke="#fff7d6" strokeWidth="3" strokeLinecap="round" initial={still ? false : { pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ delay: 0.3, duration: 0.7, ease: 'easeOut' }} />
            <motion.path d="M28 50 L42 64 L69 34" fill="none" stroke="#052e16" strokeWidth="9" strokeLinecap="round" strokeLinejoin="round" initial={still ? false : { pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ delay: 0.55, duration: 0.45, ease: 'easeOut' }} />
          </svg>
          {/* a shine that sweeps across once */}
          {!still && <motion.span className="pointer-events-none absolute inset-0 overflow-hidden rounded-full"><motion.span className="absolute -inset-y-4 w-10 -skew-x-12 bg-white/45" initial={{ x: -80 }} animate={{ x: 150 }} transition={{ delay: 1.05, duration: 0.7, ease: 'easeInOut' }} /></motion.span>}
        </motion.div>
      </div>

      <motion.p className="mt-2 text-[11px] font-extrabold uppercase tracking-[0.25em] text-amber-300" initial={still ? false : { opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.9 }}>{eyebrow}</motion.p>
      <h1 className="mt-2 flex flex-wrap justify-center gap-x-2 text-[32px] font-extrabold leading-tight">
        {words.map((w, i) => (
          <motion.span key={i} initial={still ? false : { opacity: 0, y: 22, scale: 0.9 }} animate={{ opacity: 1, y: 0, scale: 1 }} transition={{ delay: 1 + i * 0.1, type: 'spring', stiffness: 300, damping: 20 }}>{w}</motion.span>
        ))}
      </h1>
      {name && <motion.p className="mt-1 max-w-xs text-xl font-extrabold text-amber-300" initial={still ? false : { opacity: 0, scale: 0.85 }} animate={{ opacity: 1, scale: 1 }} transition={{ delay: 1 + words.length * 0.1 + 0.1, type: 'spring', stiffness: 260, damping: 18 }}>{name}</motion.p>}
      <motion.p className="mt-3 max-w-xs text-[15px] leading-relaxed text-green-100/90" initial={still ? false : { opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 1.5 }}>{body}</motion.p>

      {/* three members popping in beside each other */}
      <div className="mt-5 flex items-center justify-center -space-x-2" aria-hidden="true">
        {[0, 1, 2].map((i) => (
          <motion.span key={i} className={`flex h-9 w-9 items-center justify-center rounded-full border-2 border-green-900 ${['bg-emerald-400', 'bg-amber-300', 'bg-emerald-200'][i]}`}
            initial={still ? false : { scale: 0, y: 14 }} animate={{ scale: 1, y: 0 }} transition={{ delay: 1.6 + i * 0.12, type: 'spring', stiffness: 380, damping: 14 }}>
            <UsersRound className="h-4 w-4 text-green-950" />
          </motion.span>
        ))}
      </div>

      <motion.button onClick={onDone} className="mt-7 flex items-center gap-2 rounded-full bg-amber-400 px-8 py-3.5 text-base font-extrabold text-green-950 shadow-[0_8px_30px_rgba(251,191,36,0.35)] active:scale-95"
        initial={still ? false : { opacity: 0, y: 18 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 1.9, type: 'spring', stiffness: 280, damping: 18 }} whileTap={{ scale: 0.95 }}>
        {cta}<ArrowRight className="h-5 w-5" />
      </motion.button>
    </motion.div>
  )
}
