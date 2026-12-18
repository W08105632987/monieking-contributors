import { motion, useReducedMotion } from 'framer-motion'
import { EASE_OUT } from '@/lib/motion'

/** A ring that fills, then a tick that draws itself. Pure SVG strokes: smooth on any phone, and it never loops. */
export function CheckDraw({ size = 112, className }: { size?: number; className?: string }) {
  const reduce = useReducedMotion()
  const t = (d: number, delay = 0) => (reduce ? { duration: 0 } : { duration: d, delay, ease: EASE_OUT })
  return (
    <svg width={size} height={size} viewBox="0 0 112 112" fill="none" className={className} aria-hidden>
      <motion.circle cx="56" cy="56" r="50" className="fill-green-600" initial={{ scale: 0.6, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} transition={t(0.4)} style={{ transformOrigin: '56px 56px' }} />
      <motion.circle cx="56" cy="56" r="50" stroke="rgba(255,255,255,0.35)" strokeWidth="3" initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={t(0.6, 0.05)} />
      <motion.path d="M34 58 L50 74 L80 40" stroke="white" strokeWidth="9" strokeLinecap="round" strokeLinejoin="round" initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={t(0.45, 0.35)} />
    </svg>
  )
}
