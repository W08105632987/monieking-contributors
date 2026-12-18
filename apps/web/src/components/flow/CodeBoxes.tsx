import { useRef } from 'react'
import { cn } from '@/lib/utils'

/** A row of digit boxes over one real input (so paste, autofill and the number pad all work). Like Flutter's pin-code fields. */
export function CodeBoxes({ value, onChange, length = 6, autoFocus, invalid, groupEvery, mask }: {
  value: string; onChange: (v: string) => void; length?: number; autoFocus?: boolean; invalid?: boolean; groupEvery?: number; mask?: boolean
}) {
  const ref = useRef<HTMLInputElement>(null)
  const digits = value.padEnd(length, ' ').slice(0, length).split('')
  const active = Math.min(value.length, length - 1)
  return (
    <div className="relative" onClick={() => ref.current?.focus()}>
      <input
        ref={ref} value={value} autoFocus={autoFocus} inputMode="numeric" autoComplete="one-time-code" aria-label={`${length}-digit code`}
        onChange={(e) => onChange(e.target.value.replace(/\D/g, '').slice(0, length))}
        className="absolute inset-0 h-full w-full opacity-0"
      />
      <div className="flex justify-center gap-1.5" aria-hidden>
        {digits.map((d, i) => (
          <div key={i} className={cn('flex', groupEvery && i > 0 && i % groupEvery === 0 && 'ml-2.5')}>
            <div className={cn(
              'flex items-center justify-center rounded-xl border-2 bg-white font-extrabold text-green-950 transition-[border-color,box-shadow] duration-150 dark:bg-night-800 dark:text-white',
              length > 8 ? 'h-11 w-7 text-base' : 'h-14 w-11 text-2xl',
              invalid ? 'border-red-400' : i === active && value.length < length ? 'border-green-600 shadow-[0_0_0_3px_rgba(34,197,94,0.18)]' : d.trim() ? 'border-green-300 dark:border-night-400' : 'border-green-200 dark:border-night-500',
            )}>
              {d.trim() ? (mask ? '•' : d) : ''}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
