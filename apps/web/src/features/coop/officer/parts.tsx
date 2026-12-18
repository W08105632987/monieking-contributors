import type { ReactNode } from 'react'
import { motion } from 'framer-motion'
import { Check, Wallet } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { formatNaira, cn } from '@/lib/utils'
import type { Wallet as WalletT } from '@/types'

/** The officer's own wallet balance: where the money for the customer comes out of. Shares the app-wide ['wallet'] cache. */
export function useOfficerBalance() {
  return useQuery({
    queryKey: ['wallet'], staleTime: 5_000,
    queryFn: async () => (await api.get<WalletT>('/wallets/me')).data,
    select: (w) => w.balance_kobo,
  })
}

export function PaidFrom({ amountKobo }: { amountKobo?: number }) {
  const { data: bal } = useOfficerBalance()
  const short = amountKobo != null && bal != null && amountKobo > bal
  return (
    <div className={cn('flex items-center gap-3 rounded-2xl border px-4 py-3', short ? 'border-red-300 bg-red-50 dark:border-red-500/40 dark:bg-red-500/10' : 'border-green-100 bg-green-50 dark:border-night-500 dark:bg-night-600')}>
      <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-white text-green-700 shadow-sm dark:bg-night-500 dark:text-night-100"><Wallet className="h-4 w-4" /></span>
      <div className="min-w-0 flex-1">
        <p className="text-xs font-bold text-green-900 dark:text-white">Paid from your wallet</p>
        <p className={cn('text-[11px]', short ? 'font-semibold text-red-600' : 'text-green-600 dark:text-night-200')}>
          {bal == null ? 'Checking your balance…' : short ? `Your balance is ${formatNaira(bal)}. Fund your wallet first.` : `Balance ${formatNaira(bal)}`}
        </p>
      </div>
    </div>
  )
}

/** A big, easy-to-hit tick box. Used for every "the customer is with me / agreed" confirmation. */
export function Consent({ checked, onChange, children }: { checked: boolean; onChange: (v: boolean) => void; children: ReactNode }) {
  return (
    <button type="button" onClick={() => onChange(!checked)} role="checkbox" aria-checked={checked}
      className={cn('flex w-full items-start gap-3 rounded-2xl border-2 p-3.5 text-left transition-colors',
        checked ? 'border-green-600 bg-green-50 dark:bg-green-900/20' : 'border-green-200 bg-white dark:border-night-500 dark:bg-night-800')}>
      <motion.span animate={{ scale: checked ? 1 : 0.92 }} transition={{ duration: 0.15 }}
        className={cn('mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-lg border-2', checked ? 'border-green-600 bg-green-600 text-white' : 'border-green-300 text-transparent dark:border-night-400')}>
        <Check className="h-4 w-4" strokeWidth={3.5} />
      </motion.span>
      <span className="text-xs font-semibold leading-snug text-green-900 dark:text-night-100">{children}</span>
    </button>
  )
}

/** A two-way switch, sized for thumbs. */
export function Switch({ on, onChange, disabled, label }: { on: boolean; onChange: (v: boolean) => void; disabled?: boolean; label: string }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled} onClick={() => onChange(!on)}
      className={cn('relative h-8 w-14 shrink-0 rounded-full transition-colors duration-200 disabled:opacity-50', on ? 'bg-green-600' : 'bg-slate-300 dark:bg-night-500')}>
      <motion.span className="absolute left-1 top-1 h-6 w-6 rounded-full bg-white shadow" animate={{ x: on ? 24 : 0 }} transition={{ type: 'tween', duration: 0.18 }} />
    </button>
  )
}

export const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((s) => s[0]?.toUpperCase()).join('') || '?'
