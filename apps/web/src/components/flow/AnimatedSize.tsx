import { useEffect, useRef, useState, type ReactNode } from 'react'
import { motion, useReducedMotion } from 'framer-motion'
import { EASE_OUT } from '@/lib/motion'

/**
 * Flutter's `AnimatedSize`: the box glides to the height of whatever is inside instead of jumping.
 * Every step of a flow has a different height, and a jump between them is what makes a flow feel "staggered".
 * Put `<AnimatePresence mode="popLayout">` inside so the leaving step is taken out of the flow while the new one fades in.
 */
export function AnimatedSize({ children, className, duration = 0.32 }: { children: ReactNode; className?: string; duration?: number }) {
  const inner = useRef<HTMLDivElement>(null)
  const [h, setH] = useState<number | 'auto'>('auto')
  const reduce = useReducedMotion()

  useEffect(() => {
    const el = inner.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(() => setH(el.offsetHeight))
    ro.observe(el)
    setH(el.offsetHeight)
    return () => ro.disconnect()
  }, [])

  return (
    <motion.div
      className={className}
      style={{ position: 'relative', overflow: 'hidden' }}
      initial={false}
      animate={{ height: h }}
      transition={reduce || h === 'auto' ? { duration: 0 } : { duration, ease: EASE_OUT }}
    >
      <div ref={inner}>{children}</div>
    </motion.div>
  )
}
