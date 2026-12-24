import { useMemo } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { ArrowDownToLine, ArrowLeft, Banknote, CheckCircle2, Globe, Hand, LogIn, MousePointerClick, Receipt, ShieldAlert, ShoppingBag, Smartphone, Sparkles, Wallet, XCircle } from 'lucide-react'
import { api, getErrorMessage } from '@/lib/api'
import { EASE_OUT } from '@/lib/motion'
import { cn, formatNaira } from '@/lib/utils'
import { ago } from './PeopleSection'

interface Event { at: string; kind: string; title: string; sub: string | null; tone: 'good' | 'bad' | 'warn' | 'info'; amount_kobo: number | null }
interface Activity {
  key: string; range: string
  person: { name: string; phone: string | null; role: string; status: string | null; customer_id: string | null }
  stats: { pageviews: number; clicks: number; logins_ok: number; logins_failed: number; purchases_ok: number; purchases_failed: number; purchases_pending: number; spent_kobo: number; funded_kobo: number; withdrawn_kobo: number; first: string | null; last: string | null; networks: string[]; devices: string[] }
  insights: { tone: 'good' | 'bad' | 'warn' | 'info'; title: string; text: string }[]
  timeline: Event[]
}
const RANGES = [['today', 'Today'], ['7d', '7 days'], ['30d', '30 days']] as const
const ICON: Record<string, React.ElementType> = { login: LogIn, page: Globe, click: MousePointerClick, purchase: ShoppingBag, funding: Wallet, withdrawal: ArrowDownToLine, contribution: Banknote, visit: Hand, action: Receipt }
const TONE = {
  good: { ring: 'bg-green-100 text-green-700 dark:bg-green-500/20 dark:text-green-300', card: 'border-green-200 bg-green-50 dark:border-green-500/30 dark:bg-green-500/10', Icon: CheckCircle2 },
  bad: { ring: 'bg-red-100 text-red-700 dark:bg-red-500/20 dark:text-red-300', card: 'border-red-200 bg-red-50 dark:border-red-500/30 dark:bg-red-500/10', Icon: XCircle },
  warn: { ring: 'bg-amber-100 text-amber-700 dark:bg-amber-500/20 dark:text-amber-300', card: 'border-amber-200 bg-amber-50 dark:border-amber-500/30 dark:bg-amber-500/10', Icon: ShieldAlert },
  info: { ring: 'bg-slate-100 text-slate-600 dark:bg-night-600 dark:text-night-100', card: 'border-slate-200 bg-slate-50 dark:border-night-500 dark:bg-night-700', Icon: Sparkles },
} as const
const rise = (i: number) => ({ initial: { opacity: 0, y: 12 }, animate: { opacity: 1, y: 0, transition: { duration: 0.3, ease: EASE_OUT, delay: Math.min(i, 6) * 0.04 } } })
const dayLabel = (iso: string) => { const d = new Date(iso); const t = new Date(); const y = new Date(Date.now() - 864e5); return d.toDateString() === t.toDateString() ? 'Today' : d.toDateString() === y.toDateString() ? 'Yesterday' : d.toLocaleDateString('en-NG', { weekday: 'long', day: 'numeric', month: 'long' }) }

/** Everything one person did, as a story: who they are, what it adds up to, what to do about it, and every step newest first. */
export default function PersonActivityPage() {
  const nav = useNavigate()
  const [sp, setSp] = useSearchParams()
  const key = sp.get('key') ?? ''
  const range = (sp.get('range') as 'today' | '7d' | '30d') || '7d'
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['person-activity', key, range], enabled: !!key, placeholderData: (p) => p, refetchInterval: 20_000,
    queryFn: async () => (await api.get<Activity>('/analytics/people/activity', { params: { key, range } })).data,
  })
  const days = useMemo(() => {
    const g: { label: string; items: Event[] }[] = []
    for (const e of data?.timeline ?? []) {
      const l = dayLabel(e.at)
      let last = g[g.length - 1]
      if (!last || last.label !== l) { last = { label: l, items: [] }; g.push(last) }
      last.items.push(e)
    }
    return g
  }, [data])
  let n = 0

  return (
    <div className="min-h-dvh bg-green-50 dark:bg-night-800">
      <header className="sticky top-0 z-20 flex items-center gap-3 bg-green-50/95 px-4 py-3 backdrop-blur dark:bg-night-800/95" style={{ paddingTop: 'max(0.75rem, env(safe-area-inset-top))' }}>
        <button onClick={() => nav(-1)} aria-label="Back" className="flex h-9 w-9 items-center justify-center rounded-full border border-green-100 bg-white active:scale-95 transition-transform dark:border-night-500 dark:bg-night-700"><ArrowLeft className="h-4 w-4 text-green-700 dark:text-night-100" /></button>
        <h1 className="text-lg font-extrabold text-green-900 dark:text-white">Activity</h1>
      </header>
      <main className="mx-auto max-w-lg px-4 pb-10">
        {isError ? <p className="rounded-2xl bg-white p-4 text-sm font-bold text-red-600 dark:bg-night-700">{getErrorMessage(error)}</p> : isLoading && !data ? (
          <div className="space-y-3"><div className="h-36 animate-pulse rounded-3xl bg-green-100 dark:bg-night-600" /><div className="h-24 animate-pulse rounded-2xl bg-green-100 dark:bg-night-600" /></div>
        ) : data && (
          <>
            <motion.div {...rise(n++)} className="overflow-hidden rounded-3xl bg-gradient-to-br from-green-800 to-green-950 p-5 text-white shadow-card">
              <div className="flex items-center gap-3">
                <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-white/15 text-sm font-extrabold">{data.person.name.split(/\s+/).slice(0, 2).map((x) => x[0]).join('').toUpperCase()}</span>
                <div className="min-w-0 flex-1"><p className="truncate text-base font-extrabold">{data.person.name}</p><p className="truncate text-xs text-green-200">{data.person.phone ?? 'Not signed in'} · {data.person.role.replace('_', ' ')}</p></div>
                {data.person.customer_id && <button onClick={() => nav(`/director/customers/${data.person.customer_id}`)} className="rounded-full bg-white/15 px-3 py-1.5 text-[11px] font-bold active:scale-95 transition-transform">Profile</button>}
              </div>
              <div className="mt-4 grid grid-cols-3 gap-2 border-t border-white/15 pt-3 text-center">
                <Tiny k="First seen" v={ago(data.stats.first)} /><Tiny k="Last seen" v={ago(data.stats.last)} /><Tiny k="Pages" v={String(data.stats.pageviews)} />
              </div>
            </motion.div>

            <div className="mt-3 flex gap-2" role="tablist" aria-label="Period">
              {RANGES.map(([k, l]) => <button key={k} role="tab" aria-selected={range === k} onClick={() => setSp({ key, range: k }, { replace: true })}
                className={cn('rounded-full px-4 py-2 text-xs font-bold transition-colors', range === k ? 'bg-green-900 text-white dark:bg-copper-400 dark:text-green-950' : 'bg-white text-green-800 dark:bg-night-700 dark:text-night-100')}>{l}</button>)}
            </div>

            <motion.div {...rise(n++)} className="mt-3 grid grid-cols-2 gap-2">
              <Stat label="Sign-ins" value={`${data.stats.logins_ok}`} sub={data.stats.logins_failed ? `${data.stats.logins_failed} failed` : 'none failed'} bad={data.stats.logins_failed >= 3} />
              <Stat label="Purchases" value={`${data.stats.purchases_ok}`} sub={`${data.stats.purchases_failed} failed · ${data.stats.purchases_pending} pending`} bad={data.stats.purchases_failed > 0} />
              <Stat label="Spent" value={formatNaira(data.stats.spent_kobo)} sub="completed purchases" />
              <Stat label="Funded" value={formatNaira(data.stats.funded_kobo)} sub={`${formatNaira(data.stats.withdrawn_kobo)} withdrawn`} />
            </motion.div>

            {data.insights.length > 0 && (
              <div className="mt-3 space-y-2">
                {data.insights.map((i, k) => { const t = TONE[i.tone]; return (
                  <motion.div key={k} {...rise(n++)} className={cn('flex gap-3 rounded-2xl border p-3.5', t.card)}>
                    <span className={cn('flex h-9 w-9 shrink-0 items-center justify-center rounded-xl', t.ring)}><t.Icon className="h-5 w-5" /></span>
                    <div className="min-w-0"><p className="text-sm font-extrabold text-green-950 dark:text-white">{i.title}</p><p className="mt-0.5 text-xs leading-snug text-green-800 dark:text-night-100">{i.text}</p></div>
                  </motion.div>) })}
              </div>
            )}

            {(data.stats.networks.length > 0 || data.stats.devices.length > 0) && (
              <motion.div {...rise(n++)} className="mt-3 rounded-2xl border border-green-100 bg-white p-4 dark:border-night-500 dark:bg-night-700">
                <p className="mb-2 text-[11px] font-extrabold uppercase tracking-wider text-green-600 dark:text-night-300">Where from</p>
                {data.stats.networks.length > 0 && <p className="flex items-start gap-2 text-xs text-green-900 dark:text-night-100"><Globe className="mt-0.5 h-4 w-4 shrink-0" />{data.stats.networks.join(' · ')}</p>}
                {data.stats.devices.map((d) => <p key={d} className="mt-1.5 flex items-start gap-2 text-xs text-green-900 dark:text-night-100"><Smartphone className="mt-0.5 h-4 w-4 shrink-0" /><span className="break-all">{d}</span></p>)}
              </motion.div>
            )}

            <p className="mb-2 mt-5 px-1 text-[11px] font-extrabold uppercase tracking-wider text-green-600 dark:text-night-300">Timeline</p>
            {days.length === 0 && <p className="rounded-2xl bg-white p-4 text-center text-sm text-green-600 dark:bg-night-700 dark:text-night-300">Nothing recorded in this period.</p>}
            {days.map((d) => (
              <div key={d.label} className="mb-4">
                <p className="mb-1.5 px-1 text-xs font-extrabold text-green-800 dark:text-night-100">{d.label}</p>
                <div className="overflow-hidden rounded-2xl border border-green-100 bg-white dark:border-night-500 dark:bg-night-700">
                  {d.items.map((e, i) => { const t = TONE[e.tone]; const Icon = ICON[e.kind] ?? Sparkles; return (
                    <div key={i} className={cn('flex items-start gap-3 px-3.5 py-3', i > 0 && 'border-t border-green-50 dark:border-night-600')}>
                      <span className={cn('mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl', t.ring)}><Icon className="h-4 w-4" /></span>
                      <div className="min-w-0 flex-1"><p className="text-sm font-bold leading-snug text-green-950 dark:text-white">{e.title}</p>{e.sub && <p className="break-words text-[11px] text-green-600 dark:text-night-300">{e.sub}</p>}</div>
                      <div className="shrink-0 text-right">{e.amount_kobo ? <p className="text-xs font-extrabold text-green-900 dark:text-white">{formatNaira(e.amount_kobo)}</p> : null}<p className="text-[10px] text-green-500 dark:text-night-400">{new Date(e.at).toLocaleTimeString('en-NG', { hour: '2-digit', minute: '2-digit' })}</p></div>
                    </div>) })}
                </div>
              </div>
            ))}
          </>
        )}
      </main>
    </div>
  )
}
const Tiny = ({ k, v }: { k: string; v: string }) => <div><p className="text-[10px] font-bold uppercase tracking-wide text-green-300">{k}</p><p className="mt-0.5 text-sm font-extrabold">{v}</p></div>
const Stat = ({ label, value, sub, bad }: { label: string; value: string; sub: string; bad?: boolean }) => (
  <div className="rounded-2xl border border-green-100 bg-white p-3.5 dark:border-night-500 dark:bg-night-700">
    <p className="text-[11px] font-bold text-green-600 dark:text-night-300">{label}</p><p className="mt-0.5 text-xl font-extrabold text-green-950 dark:text-white">{value}</p>
    <p className={cn('text-[11px] font-semibold', bad ? 'text-red-600' : 'text-green-600 dark:text-night-300')}>{sub}</p>
  </div>
)
