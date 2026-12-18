import { motion, useReducedMotion } from 'framer-motion'
import { EASE_OUT } from '@/lib/motion'
import { cn } from '@/lib/utils'

/**
 * Material-style segmented progress: one thin segment per step. The fill is a transform (scaleX), so it runs on the GPU and never
 * touches layout. `current` is the 0-based index of the step the person is on; steps before it are full.
 */
export function StepBar({ labels, current, className, tone = 'light' }: { labels: string[]; current: number; className?: string; tone?: 'light' | 'dark' }) {
  const reduce = useReducedMotion()
  const track = tone === 'light' ? 'bg-white/20' : 'bg-green-200 dark:bg-night-500'
  const fill = tone === 'light' ? 'bg-amber-300' : 'bg-green-600'
  return (
    <div className={cn('w-full', className)} role="progressbar" aria-valuemin={1} aria-valuemax={labels.length} aria-valuenow={Math.min(current + 1, labels.length)}>
      <div className="flex gap-1.5">
        {labels.map((l, i) => (
          <div key={l} className={cn('h-1.5 flex-1 overflow-hidden rounded-full', track)}>
            <motion.div
              className={cn('h-full w-full origin-left rounded-full', fill)}
              initial={false}
              animate={{ scaleX: i < current ? 1 : i === current ? 0.5 : 0 }}
              transition={reduce ? { duration: 0 } : { duration: 0.45, ease: EASE_OUT }}
            />
          </div>
        ))}
      </div>
      <p className={cn('mt-2 text-xs font-semibold', tone === 'light' ? 'text-green-200' : 'text-green-700 dark:text-night-200')}>
        Step {Math.min(current + 1, labels.length)} of {labels.length}<span className="mx-1.5 opacity-50">·</span>{labels[Math.min(current, labels.length - 1)]}
      </p>
    </div>
  )
}
