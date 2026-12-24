import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { Activity, AlertTriangle, ChevronRight, Search, UserRound } from 'lucide-react'
import { api } from '@/lib/api'
import { EASE_OUT } from '@/lib/motion'
import { cn } from '@/lib/utils'

export interface Person {
  key: string; name: string; phone: string | null; role: string; registered: boolean; first: string | null; last: string | null
  logins_ok: number; logins_failed: number; actions: number; failed_actions: number; pages: number; clicks: number
  purchases_ok: number; purchases_failed: number; purchases_pending: number; ip: string | null; device: string | null; flag: string | null
}
interface People { total: number; signed_in: number; visitors: number; failed_logins: number; people: Person[] }

export const ago = (iso: string | null) => {
  if (!iso) return '—'
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)}m ago`
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`
  return new Date(iso).toLocaleDateString('en-NG', { day: 'numeric', month: 'short' })
}

/** Everyone who touched the app (signed in or not, from the server's own log as well as the browser tracker), each with a View activity button. */
export function PeopleSection({ range }: { range: 'today' | '7d' | '30d' | 'all' }) {
  const nav = useNavigate()
  const [q, setQ] = useState('')
  const r = range === 'all' ? '30d' : range
  const { data, isLoading } = useQuery({
    queryKey: ['people', r, q], placeholderData: (p) => p, refetchInterval: 30_000,
    queryFn: async () => (await api.get<People>('/analytics/people', { params: { range: r, q: q || undefined } })).data,
  })
  return (
    <div className="mt-4 rounded-2xl border border-green-100 bg-white p-4 shadow-card dark:border-night-600 dark:bg-night-700">
      <div className="flex items-center justify-between">
        <p className="text-sm font-bold text-green-900 dark:text-white">Everyone who came in</p>
        <span className="text-[11px] text-green-600 dark:text-night-300">updates every 30s</span>
      </div>
      <div className="mt-3 grid grid-cols-4 gap-2 text-center">
        {[['People', data?.total], ['Signed in', data?.signed_in], ['Visitors', data?.visitors], ['Failed logins', data?.failed_logins]].map(([k, v]) => (
          <div key={k as string} className="rounded-xl bg-green-50 px-1 py-2 dark:bg-night-600"><p className={cn('text-lg font-extrabold', k === 'Failed logins' && Number(v) > 0 ? 'text-red-600' : 'text-green-900 dark:text-white')}>{v ?? '—'}</p><p className="text-[10px] font-semibold text-green-600 dark:text-night-300">{k}</p></div>
        ))}
      </div>
      <div className="relative mt-3">
        <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-green-500" />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name, phone or IP" aria-label="Search people"
          className="w-full rounded-xl border border-green-200 bg-white py-2.5 pl-9 pr-3 text-sm font-semibold text-green-900 outline-none focus:border-green-500 dark:border-night-400 dark:bg-night-800 dark:text-white" />
      </div>
      <ul className="mt-2">
        {isLoading && !data && [0, 1, 2].map((i) => <li key={i} className="my-2 h-16 animate-pulse rounded-xl bg-green-100 dark:bg-night-600" />)}
        {data?.people.map((p, i) => (
          <motion.li key={p.key} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0, transition: { duration: 0.25, ease: EASE_OUT, delay: Math.min(i, 8) * 0.02 } }}
            className="border-b border-green-50 last:border-0 dark:border-night-600">
            <button onClick={() => nav(`/director/metrics/person?key=${encodeURIComponent(p.key)}&range=${r}`)} className="flex w-full items-center gap-3 py-3 text-left active:opacity-70">
              <span className={cn('flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl text-xs font-extrabold', p.registered ? 'bg-green-100 text-green-800 dark:bg-night-600 dark:text-white' : 'bg-slate-100 text-slate-500 dark:bg-night-600 dark:text-night-200')}>
                {p.registered ? p.name.split(/\s+/).slice(0, 2).map((x) => x[0]).join('').toUpperCase() : <UserRound className="h-4 w-4" />}
              </span>
              <span className="min-w-0 flex-1">
                <span className="flex items-center gap-1.5"><span className={cn('truncate text-sm font-bold', p.registered ? 'text-green-900 dark:text-white' : 'text-green-600 dark:text-night-200')}>{p.name}</span>
                  {p.flag && <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-500" aria-label={p.flag} />}</span>
                <span className="block truncate text-[11px] text-green-600 dark:text-night-300">{p.registered ? `${p.phone ?? ''} · ${p.role.replace('_', ' ')}` : p.ip ?? 'unknown address'} · {ago(p.last)}</span>
                <span className="mt-1 flex flex-wrap gap-1 text-[10px] font-bold">
                  <Chip>{p.pages} pages</Chip>
                  {p.logins_ok > 0 && <Chip tone="good">{p.logins_ok} sign-in{p.logins_ok > 1 ? 's' : ''}</Chip>}
                  {p.logins_failed > 0 && <Chip tone="bad">{p.logins_failed} failed sign-in{p.logins_failed > 1 ? 's' : ''}</Chip>}
                  {p.purchases_ok > 0 && <Chip tone="good">{p.purchases_ok} bought</Chip>}
                  {p.purchases_failed > 0 && <Chip tone="bad">{p.purchases_failed} failed</Chip>}
                  {p.purchases_pending > 0 && <Chip tone="warn">{p.purchases_pending} pending</Chip>}
                  {p.flag && <Chip tone="warn">{p.flag}</Chip>}
                </span>
              </span>
              <span className="flex shrink-0 items-center gap-0.5 text-[11px] font-bold text-green-700 dark:text-night-100"><Activity className="h-3.5 w-3.5" />Activity<ChevronRight className="h-4 w-4" /></span>
            </button>
          </motion.li>
        ))}
        {data && data.people.length === 0 && <li className="py-4 text-center text-sm text-green-600 dark:text-night-300">No one in this period.</li>}
      </ul>
    </div>
  )
}

const TONES = { good: 'bg-green-100 text-green-800 dark:bg-green-500/20 dark:text-green-200', bad: 'bg-red-100 text-red-700 dark:bg-red-500/20 dark:text-red-200', warn: 'bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200', info: 'bg-slate-100 text-slate-700 dark:bg-night-600 dark:text-night-100' }
function Chip({ children, tone = 'info' }: { children: React.ReactNode; tone?: keyof typeof TONES }) {
  return <span className={cn('rounded-full px-2 py-0.5', TONES[tone])}>{children}</span>
}
