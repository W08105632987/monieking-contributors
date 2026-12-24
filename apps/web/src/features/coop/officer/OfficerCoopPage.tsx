import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { ChevronDown, ChevronRight, Search, ShieldAlert, UserPlus, UserRound, Users } from 'lucide-react'
import { cn, formatNaira } from '@/lib/utils'
import { EASE_OUT } from '@/lib/motion'
import { Card, CoopPage, Empty, LoadError, Pill, Skel } from '../ui'
import { initials } from './parts'
import { useOfficerCustomers, useOfficerOthers, type OfficerCustomerRow, type OfficerOther } from './officerApi'
import { AddCustomerSheet } from './AddCustomerSheet'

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
  const [openOthers, setOpenOthers] = useState(false)
  const [adding, setAdding] = useState<OfficerOther | null>(null)
  const { data, isLoading, isError, error, refetch } = useOfficerCustomers(q.trim())
  const othersQ = useOfficerOthers(q.trim(), openOthers)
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

      {data && (
        <p className="mt-3 text-center text-xs font-semibold text-green-600 dark:text-night-200">
          {data.zone_total} customers in your zone · {data.total} ready for the cooperative{data.not_listed_total > 0 ? ` · ${data.not_listed_total} not listed` : ''}
        </p>
      )}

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

      {/* the zone's customers who are not in the list above, why, and a way to add them */}
      {!!data && data.not_listed_total > 0 && (
        <div className="mb-8 mt-2">
          <button onClick={() => setOpenOthers((v) => !v)} aria-expanded={openOthers}
            className="flex w-full items-center gap-3 rounded-2xl border border-amber-300 bg-amber-50 p-4 text-left dark:border-amber-500/30 dark:bg-amber-500/10">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-amber-200 text-amber-900 dark:bg-amber-500/20 dark:text-amber-200"><UserPlus className="h-5 w-5" /></span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-extrabold text-amber-950 dark:text-amber-100">{data.not_listed_total} not in your list</p>
              <p className="text-xs text-amber-900 dark:text-amber-200">They signed up on their own. Tap to see why, and add the ones who are with you.</p>
            </div>
            <ChevronDown className={cn('h-5 w-5 shrink-0 text-amber-800 transition-transform duration-200', openOthers && 'rotate-180')} />
          </button>
          <AnimatePresence initial={false}>
            {openOthers && (
              <motion.div initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto', transition: { duration: 0.28, ease: EASE_OUT } }} exit={{ opacity: 0, height: 0, transition: { duration: 0.18 } }} className="overflow-hidden">
                <div className="space-y-2 pt-2">
                  {othersQ.isLoading && !othersQ.data ? <Skel h="h-20" /> : (othersQ.data?.items ?? []).map((o) => (
                    <Card key={o.id}>
                      <div className="flex items-start gap-3">
                        <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-slate-100 text-sm font-extrabold text-slate-700 dark:bg-night-600 dark:text-night-100">{initials(o.name)}</span>
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-sm font-extrabold text-green-900 dark:text-white">{o.name}</p>
                          <p className="mt-0.5 text-[11px] leading-snug text-green-600 dark:text-night-200">{o.reason_text}</p>
                          {o.can_add && <button onClick={() => setAdding(o)} className="mt-2 rounded-full bg-green-900 px-4 py-1.5 text-xs font-bold text-white active:scale-95 transition-transform dark:bg-copper-400 dark:text-green-950">Add to my list</button>}
                        </div>
                      </div>
                    </Card>
                  ))}
                  {othersQ.data && othersQ.data.items.length === 0 && <p className="py-3 text-center text-xs text-green-600 dark:text-night-200">No one matches your search.</p>}
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      )}
      <AddCustomerSheet open={!!adding} onClose={() => setAdding(null)} customer={adding} />
    </CoopPage>
  )
}
