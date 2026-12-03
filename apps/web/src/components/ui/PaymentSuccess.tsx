import { useEffect, useState, type ReactNode } from 'react'
import { motion, useReducedMotion } from 'framer-motion'
import { formatNaira } from '@/lib/utils'
import { fireConfetti } from '@/lib/confetti'

/**
 * The "your payment went through" screen used inside a payment sheet (Groups and the Cooperative):
 * a badge that pops with a drawn tick and ripple rings, a confetti burst and a phone buzz, the amount counting up,
 * and a receipt whose lines slide in one by one. The caller passes its own button(s) as children, so each module keeps its look.
 * Reduced-motion users get the finished screen straight away, with no confetti.
 */
export interface ReceiptRow { label: string; value: string; strong?: boolean }
interface Props { title: string; amountKobo: number; reference?: string; rows: ReceiptRow[]; note?: string; testNote?: string; children: ReactNode }

function useCountUp(target: number, still: boolean, ms = 900) {
  const [v, setV] = useState(still ? target : 0)
  useEffect(() => {
    if (still) { setV(target); return }
    let raf = 0
    const t0 = performance.now()
    const tick = (now: number) => {
      const p = Math.min(1, (now - t0) / ms)
      setV(Math.round(target * (1 - Math.pow(1 - p, 3))))
      if (p < 1) raf = requestAnimationFrame(tick)
    }
    const start = window.setTimeout(() => { raf = requestAnimationFrame(tick) }, 450)
    return () => { clearTimeout(start); cancelAnimationFrame(raf) }
  }, [target, still, ms])
  return v
}

const SPARKS = Array.from({ length: 10 }, (_, i) => { const a = (i / 10) * Math.PI * 2; return { x: Math.cos(a) * 58, y: Math.sin(a) * 58, gold: i % 2 === 0 } })

export function PaymentSuccess({ title, amountKobo, reference, rows, note, testNote, children }: Props) {
  const reduce = useReducedMotion()
  const still = !!reduce
  const shown = useCountUp(amountKobo, still)
  useEffect(() => {
    try { navigator.vibrate?.([25, 40, 25]) } catch { /* not every phone buzzes */ }
    if (still) return
    fireConfetti({ count: 110, duration: 2600 })
    const t = setTimeout(() => fireConfetti({ count: 60, duration: 2000 }), 380)
    return () => clearTimeout(t)
  }, [still])

  return (
    <div className="space-y-4 text-center" role="status" aria-live="polite">
      <div className="relative mx-auto flex h-28 w-28 items-center justify-center">
        {!still && [0, 0.3].map((d) => (
          <motion.span key={d} className="absolute h-20 w-20 rounded-full border-2 border-green-400/70" initial={{ scale: 0.8, opacity: 0 }} animate={{ scale: [0.8, 1.9], opacity: [0.8, 0] }} transition={{ delay: 0.35 + d, duration: 1.3, ease: 'easeOut' }} />
        ))}
        {!still && SPARKS.map((p, i) => (
          <motion.span key={i} className={`absolute h-1.5 w-1.5 rounded-full ${p.gold ? 'bg-amber-400' : 'bg-green-400'}`} initial={{ x: 0, y: 0, scale: 0, opacity: 0 }} animate={{ x: p.x, y: p.y, scale: [0, 1.3, 0], opacity: [0, 1, 0] }} transition={{ delay: 0.55, duration: 0.9, ease: 'easeOut' }} />
        ))}
        <motion.div className="relative flex h-20 w-20 items-center justify-center rounded-full shadow-[0_8px_30px_rgba(22,163,74,0.45)]" style={{ background: 'linear-gradient(145deg, #4ade80 0%, #16a34a 55%, #166534 100%)' }}
          initial={still ? false : { scale: 0, rotate: -20 }} animate={{ scale: 1, rotate: 0 }} transition={{ delay: 0.1, type: 'spring', stiffness: 280, damping: 15 }}>
          <svg viewBox="0 0 80 80" className="h-full w-full">
            <motion.path d="M24 41 L35 52 L57 28" fill="none" stroke="#fff" strokeWidth="7" strokeLinecap="round" strokeLinejoin="round" initial={still ? false : { pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ delay: 0.4, duration: 0.4, ease: 'easeOut' }} />
          </svg>
        </motion.div>
      </div>

      <div>
        <motion.p className="text-[11px] font-extrabold uppercase tracking-[0.2em] text-green-600 dark:text-night-300" initial={still ? false : { opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.5 }}>{title}</motion.p>
        <motion.p className="mt-1 text-[34px] font-extrabold leading-none tracking-tight text-green-900 dark:text-white" initial={still ? false : { opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }} transition={{ delay: 0.45, type: 'spring', stiffness: 260, damping: 18 }}>{formatNaira(shown)}</motion.p>
        {reference && <p className="mt-1.5 text-[11px] text-green-600 dark:text-night-300">Reference {reference}</p>}
      </div>

      {/* the receipt */}
      <motion.div className="overflow-hidden rounded-2xl border border-green-100 bg-white text-left shadow-card dark:border-night-500 dark:bg-night-700" initial={still ? false : { opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.7, duration: 0.4 }}>
        <div className="h-1.5 bg-gradient-to-r from-green-500 via-emerald-400 to-amber-400" />
        <ul className="divide-y divide-dashed divide-green-200 px-4 py-1 dark:divide-night-500">
          {rows.map((r, i) => (
            <motion.li key={i} className="flex items-baseline justify-between gap-3 py-2.5 text-sm" initial={still ? false : { opacity: 0, x: -10 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: 0.85 + i * 0.09 }}>
              <span className="text-green-700 dark:text-night-200">{r.label}</span>
              <span className={`text-right ${r.strong ? 'text-base font-extrabold text-green-900 dark:text-white' : 'font-bold text-green-900 dark:text-white'}`}>{r.value}</span>
            </motion.li>
          ))}
        </ul>
      </motion.div>
      {note && <p className="text-xs text-green-700 dark:text-night-200">{note}</p>}
      {testNote && <p className="rounded-xl bg-amber-50 px-3 py-2 text-[11px] font-bold text-amber-800 dark:bg-amber-900/30 dark:text-amber-200">{testNote}</p>}
      <motion.div initial={still ? false : { opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 1.1 + rows.length * 0.09 }}>{children}</motion.div>
    </div>
  )
}
