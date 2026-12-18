import type { ReactNode } from 'react'
import { motion } from 'framer-motion'
import { haptic } from '@/lib/haptics'
import { cn } from '@/lib/utils'

/** One button for every step of a flow: 56px tall, a soft press (scale) and a spinner while it works. */
export function FlowButton({ children, onClick, disabled, loading, variant = 'primary', className, type = 'button' }: {
  children: ReactNode; onClick?: () => void; disabled?: boolean; loading?: boolean; variant?: 'primary' | 'ghost' | 'text' | 'danger'; className?: string; type?: 'button' | 'submit'
}) {
  const off = disabled || loading
  const look = {
    primary: 'h-14 bg-green-900 text-white shadow-card dark:bg-copper-400 dark:text-green-950',
    danger: 'h-14 bg-red-600 text-white shadow-card',
    ghost: 'h-14 border border-green-300 bg-transparent text-green-900 dark:border-night-400 dark:text-white',
    text: 'h-11 text-green-700 dark:text-night-200',
  }[variant]
  return (
    <motion.button
      type={type} disabled={off}
      whileTap={off ? undefined : { scale: 0.975 }}
      transition={{ duration: 0.12 }}
      onClick={() => { if (off) return; haptic('tap'); onClick?.() }}
      className={cn('flex w-full items-center justify-center gap-2 rounded-2xl px-4 text-sm font-bold disabled:opacity-45', look, className)}
    >
      {loading && <span className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent" aria-hidden />}
      {children}
    </motion.button>
  )
}
