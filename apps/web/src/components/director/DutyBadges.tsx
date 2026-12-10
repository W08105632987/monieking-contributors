import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, BadgeDollarSign, Calculator, Coins, Shield, ShieldCheck, UserCheck } from 'lucide-react'
import { api } from '@/lib/api'
import { cn, formatDate } from '@/lib/utils'

export type Duty = { key: string; label: string; area: 'Cooperative' | 'Groups'; granted_by: string | null; granted_at: string | null }

const LOOK: Record<string, { icon: typeof Shield; cls: string }> = {
  coop_treasurer_user_id: { icon: Coins, cls: 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300' },
  coop_accountant_user_id: { icon: Calculator, cls: 'bg-blue-100 text-blue-800 dark:bg-blue-950/50 dark:text-blue-300' },
  coop_final_release: { icon: UserCheck, cls: 'bg-purple-100 text-purple-800 dark:bg-purple-950/50 dark:text-purple-300' },
  groups_finance_officer: { icon: BadgeDollarSign, cls: 'bg-green-100 text-green-800 dark:bg-green-950/50 dark:text-green-300' },
  groups_finance_supervisor: { icon: ShieldCheck, cls: 'bg-teal-100 text-teal-800 dark:bg-teal-950/50 dark:text-teal-300' },
  groups_accountant: { icon: Calculator, cls: 'bg-blue-100 text-blue-800 dark:bg-blue-950/50 dark:text-blue-300' },
  groups_risk_officer: { icon: AlertTriangle, cls: 'bg-red-100 text-red-700 dark:bg-red-950/50 dark:text-red-300' },
}

/** Who holds which duty. One request feeds every badge on the screen. */
export function useDirectorDuties() {
  return useQuery({
    queryKey: ['director-duties'],
    queryFn: async () => (await api.get<{ duties: Record<string, Duty[]> }>('/director-todo/duties')).data.duties,
    staleTime: 60_000,
  })
}

function whereFrom(d: Duty): string {
  if (d.area === 'Cooperative') return 'Cooperative duty. Set on the Cooperative Roles page.'
  const by = d.granted_by ? `granted by ${d.granted_by}` : 'granted'
  return `Groups duty, ${by}${d.granted_at ? ` on ${formatDate(d.granted_at)}` : ''}.`
}

/** Every director wears "Director"; each extra duty they hold shows as its own badge. Tap a badge to see where it came from. */
export function DutyBadges({ userId, className }: { userId: string; className?: string }) {
  const { data } = useDirectorDuties()
  const [open, setOpen] = useState<string | null>(null)
  const duties = data?.[userId] ?? []
  const shown = duties.find(d => d.key === open)
  return (
    <div className={className}>
      <div className="flex flex-wrap gap-1.5">
        <span className="inline-flex items-center gap-1 rounded-full bg-green-900 px-2 py-0.5 text-[10px] font-extrabold text-amber-300 dark:bg-night-100 dark:text-night-900">
          <Shield className="h-3 w-3" /> Director
        </span>
        {duties.map(d => {
          const look = LOOK[d.key] ?? { icon: Shield, cls: 'bg-gray-100 text-gray-700' }
          const Icon = look.icon
          return (
            <button key={d.key} type="button" onClick={() => setOpen(open === d.key ? null : d.key)} aria-pressed={open === d.key}
              className={cn('inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-bold active:scale-95 transition-transform', look.cls, open === d.key && 'ring-2 ring-current')}>
              <Icon className="h-3 w-3" /> {d.label}
              <span className="opacity-60">· {d.area === 'Cooperative' ? 'Coop' : 'Groups'}</span>
            </button>
          )
        })}
        {data && duties.length === 0 && <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[10px] font-semibold text-gray-500 dark:bg-night-600 dark:text-night-300">No extra duties</span>}
      </div>
      {shown && <p className="mt-1.5 text-[11px] leading-snug text-green-700 dark:text-night-200">{whereFrom(shown)}</p>}
    </div>
  )
}
