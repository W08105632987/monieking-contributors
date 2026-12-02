import { useState, type ReactNode } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'

/**
 * Lets a block that arrives AFTER the page has drawn (a banner, a history list) ease in instead of popping:
 * its height opens smoothly so everything below slides down gently, while the content fades up.
 * Put spacing (mt-/mb-) on a child, not on this wrapper. Respects "reduce motion".
 */
export function Reveal({ show = true, delay = 0, children }: { show?: boolean; delay?: number; children: ReactNode }) {
  const reduce = useReducedMotion()
  const [settled, setSettled] = useState(false)
  return (
    <AnimatePresence initial>
      {show && (
        <motion.div
          key="reveal"
          initial={reduce ? false : { height: 0, opacity: 0, y: 8 }}
          animate={{ height: 'auto', opacity: 1, y: 0 }}
          exit={reduce ? { opacity: 0 } : { height: 0, opacity: 0 }}
          transition={{ height: { duration: 0.4, ease: [0.22, 1, 0.36, 1], delay }, opacity: { duration: 0.5, delay: delay + 0.1 }, y: { duration: 0.5, delay: delay + 0.1, ease: [0.22, 1, 0.36, 1] } }}
          // clip only while the height is moving, so shadows and the pressed-in banner edges are never cut off afterwards
          style={{ overflow: settled ? 'visible' : 'hidden' }}
          onAnimationComplete={() => setSettled(true)}
        >
          {children}
        </motion.div>
      )}
    </AnimatePresence>
  )
}
