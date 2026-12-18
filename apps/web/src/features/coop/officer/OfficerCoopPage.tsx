import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { ChevronRight, Search, ShieldAlert, UserRound, Users } from 'lucide-react'
import { cn, formatNaira } from '@/lib/utils'
import { EASE_OUT } from '@/lib/motion'
import { Card, CoopPage, Empty, LoadError, Pill, Skel } from '../ui'
import { initials } from './parts'
import { useOfficerCustomers, type OfficerCustomerRow } from './officerApi'

type Filter = 'all' | 'members' | 'not' | 'nin'
const FILTERS: { key: Filter; label: string }[] = [
  { key: 'all', label: 'All' }, { key: 'members', label: 'Members' }, { key: 'not', label: 'Not joined' }, { key: 'nin', label: 'Needs NIN' },
]

const match = (c: OfficerCustomerRow, f: Filter) =>
  f === 'all' ? true : f === 'members' ? c.is_member : f === 'not' ? !c.is_member : !c.nin_verified

/** The officer's cooperative home: her zone's customers and where each one stands. Tap one to act for them. */
export default function OfficerCoopPage() {
  const nav = useNavigate()
  const [q, setQ] = useState('')
  const [f, setF] = useState<Filter>('all')
  const { data, isLoading, isError, error, refetch } = useOfficerCustomers(q.trim())
  const items = useMemo(() => (data?.items ?? []).filter((c) => match(c, f)), [data, f])
  const counts = useMemo(() => {
    const all = data?.items ?? []
    return { members: all.filter((c) => c.is_member).length, not: all.filter((c) => !c.is_member).length, nin: all.filter((c) => !c.nin_verified).length }
  }, [data])

  return (
    <CoopPage title="Cooperative" subtitle="Join and manage your customers" back="/officer/dashboard">
      <div className="grid grid-cols-3 gap-2">
        {[['Members', counts.members], ['Not joined', counts.not], ['Need NIN', counts.nin]].map(([k, v]) => (
          <div key={k as string} className="rounded-2xl border border-green-100 bg-white px-3 py-3 text-center shadow-card dark:border-night-500 dark:bg-night-700">
            <p className="text-xl font-extrabold text-green-900 dark:text-white">{v}</p>
            <p className="text-[11px] font-semibold text-green-600 dark:text-night-200">{k}</p>
          </div>
        ))}
      </div>

      <div className="sticky top-0 z-10 -mx-4 mt-4 bg-green-50/95 px-4 pb-2 pt-1 dark:bg-night-800/95">
        <div className="relative">
          <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-green-500" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name or phone" aria-label="Search customers"
            className="w-full rounded-2xl border border-green-200 bg-white py-3.5 pl-11 pr-4 text-sm font-semibold text-green-900 outline-none transition-colors focus:border-green-500 dark:border-night-400 dark:bg-night-700 dark:text-white" />
        </div>
        <div className="mt-2 flex gap-2 overflow-x-auto pb-1" role="tablist" aria-label="Filter customers">
          {FILTERS.map((x) => (
            <button key={x.key} role="tab" aria-selected={f === x.key} onClick={() => setF(x.key)}
              className={cn('shrink-0 rounded-full px-4 py-2 text-xs font-bold transition-colors', f === x.key ? 'bg-green-900 text-white dark:bg-copper-400 dark:text-green-950' : 'bg-white text-green-800 dark:bg-night-700 dark:text-night-100')}>
              {x.label}
            </button>
          ))}
        </div>
      </div>

      {isError ? <LoadError error={error} onRetry={() => refetch()} /> : isLoading && !data ? (
        <div className="mt-2 space-y-2"><Skel h="h-20" /><Skel h="h-20" /><Skel h="h-20" /></div>
      ) : items.length === 0 ? (
        <Empty icon={<Users className="h-7 w-7" />} title={q ? 'No one matches' : 'No customers here yet'}
          text={q ? 'Check the spelling, or search by phone number.' : 'Customers you register show up here, ready to join the cooperative.'} />
      ) : (
        <div className="mt-2 space-y-2 pb-6">
          <AnimatePresence initial={false}>
            {items.map((c, i) => (
              <motion.div key={c.id} layout="position" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0, transition: { duration: 0.26, ease: EASE_OUT, delay: Math.min(i, 8) * 0.025 } }} exit={{ opacity: 0, transition: { duration: 0.12 } }}>
                <Card onClick={() => nav(`/officer/coop/${c.id}`)}>
                  <div className="flex items-center gap-3">
                    <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-green-100 text-sm font-extrabold text-green-800 dark:bg-night-600 dark:text-night-100">{initials(c.name) || <UserRound className="h-5 w-5" />}</span>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-extrabold text-green-900 dark:text-white">{c.name}</p>
                      <div className="mt-1 flex flex-wrap items-center gap-1.5">
                        {c.is_member ? <Pill tone="green">Member</Pill> : <Pill tone="grey">Not joined</Pill>}
                        {!c.nin_verified && <Pill tone="amber"><ShieldAlert className="h-3 w-3" />NIN needed</Pill>}
                      </div>
                    </div>
                    <div className="text-right">
                      {c.is_member && <p className="text-sm font-extrabold text-green-900 dark:text-white">{formatNaira(c.balance_kobo)}</p>}
                      <ChevronRight className="ml-auto h-5 w-5 text-green-400" />
                    </div>
                  </div>
                </Card>
              </motion.div>
            ))}
          </AnimatePresence>
        </div>
      )}
    </CoopPage>
  )
}
