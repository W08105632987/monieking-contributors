import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { AlertOctagon, AlertTriangle, ArrowLeft, Check, ChevronRight, CheckCircle2, Clock, Info, RefreshCw, ShieldCheck } from 'lucide-react'
import toast from '@/lib/notify'
import { api, getErrorMessage } from '@/lib/api'
import { haptic } from '@/lib/haptics'
import { EASE_OUT } from '@/lib/motion'
import { cn, formatDateTime } from '@/lib/utils'
import { FlowButton } from '@/components/flow'

/* ───────── types: what GET /system-alerts/:id returns ───────── */
type Section =
  | { kind: 'kv'; title: string; rows: { k: string; v: string | number | boolean | null }[]; note?: string }
  | { kind: 'table'; title: string; columns: string[]; rows: (string | number)[][]; key?: string; note?: string }
  | { kind: 'groups'; title: string; groups: { title: string; note?: string; items: { label: string; sub: string; href: string | null; extra?: string }[] }[] }
  | { kind: 'note'; title: string; text: string }
  | { kind: 'link'; title: string; label: string; href: string }

interface AlertPage {
  id: string; severity: 'info' | 'warning' | 'critical'; category: string; title: string; occurrences: number; status: 'open' | 'acknowledged' | 'resolved'
  created_at: string; last_seen_at: string; resolved_at: string | null
  guide: { title: string; what: string; why: string; do: string[] }
  evidence: Section[]
  actions: { key: string; label: string; primary?: boolean; hint?: string; needs_selection?: boolean }[]
}
interface ActionResult { result: { checked?: number; cleared?: number; confirmed?: number; status?: string; message?: string; results?: { reference: string; verdict: string; text: string }[] }; status: string }

const TONE = {
  critical: { grad: 'from-red-700 to-red-900', chip: 'bg-red-100 text-red-700 dark:bg-red-500/20 dark:text-red-200', Icon: AlertOctagon, label: 'Critical' },
  warning: { grad: 'from-amber-500 to-amber-700', chip: 'bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200', Icon: AlertTriangle, label: 'Warning' },
  info: { grad: 'from-sky-600 to-sky-800', chip: 'bg-blue-100 text-blue-700 dark:bg-blue-500/20 dark:text-blue-200', Icon: Info, label: 'Info' },
} as const

const VERDICT: Record<string, string> = {
  settled: 'bg-green-100 text-green-800 dark:bg-green-500/20 dark:text-green-200',
  received: 'bg-blue-100 text-blue-800 dark:bg-blue-500/20 dark:text-blue-200',
  not_paid: 'bg-red-100 text-red-700 dark:bg-red-500/20 dark:text-red-200',
  unreachable: 'bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200',
}

/** Every card rises a little as it appears: opacity + transform only, a short stagger, and it never loops. */
const rise = (i: number) => ({ initial: { opacity: 0, y: 14 }, animate: { opacity: 1, y: 0, transition: { duration: 0.32, ease: EASE_OUT, delay: Math.min(i, 7) * 0.045 } } })
const card = 'rounded-2xl border border-green-100 bg-white p-4 shadow-card dark:border-night-500 dark:bg-night-700'
const h2 = 'mb-2 text-[11px] font-extrabold uppercase tracking-wider text-green-600 dark:text-night-300'

/** One alert, on a full page of its own: what it means, why it matters, what to do, the evidence, and the buttons that settle it. */
export default function AlertDetailPage() {
  const { id } = useParams()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [report, setReport] = useState<ActionResult['result'] | null>(null)

  const { data: a, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['system-alert', id], enabled: !!id,
    queryFn: async () => (await api.get<AlertPage>(`/system-alerts/${id}`)).data,
  })
  const refresh = () => { qc.invalidateQueries({ queryKey: ['system-alert', id] }); qc.invalidateQueries({ queryKey: ['system-alerts'] }); qc.invalidateQueries({ queryKey: ['system-alerts-summary'] }) }

  const status = useMutation({
    mutationFn: async (what: 'acknowledge' | 'resolve') => (await api.post(`/system-alerts/${id}/${what}`)).data,
    onSuccess: (_d, what) => { haptic('success'); toast.success(what === 'resolve' ? 'Marked as resolved' : 'Marked as acknowledged'); refresh(); if (what === 'resolve') nav('/director/alerts', { replace: true }) },
    onError: (e) => toast.error(getErrorMessage(e)),
  })
  const act = useMutation({
    mutationFn: async ({ key, references }: { key: string; references?: string[] }) => (await api.post<ActionResult>(`/system-alerts/${id}/actions/${key}`, { references: references ?? [] })).data,
    onSuccess: (r) => { setReport(r.result); setPicked(new Set()); haptic('success'); refresh(); if (r.status === 'resolved') toast.success('All clear. This alert is resolved.') },
    onError: (e) => toast.error(getErrorMessage(e)),
  })

  // the settlement table is where a person picks payments to confirm
  const selectable = useMemo(() => !!a?.actions.some((x) => x.needs_selection), [a])
  useEffect(() => { setPicked(new Set()); setReport(null) }, [id])

  if (isError) return <Shell onBack={() => nav(-1)}><div className={card}><p className="text-sm font-bold text-red-600">{getErrorMessage(error)}</p><div className="mt-3"><FlowButton onClick={() => refetch()}>Try again</FlowButton></div></div></Shell>
  if (isLoading || !a) return <Shell onBack={() => nav(-1)}><div className="space-y-3"><div className="h-40 animate-pulse rounded-3xl bg-green-100 dark:bg-night-600" /><div className="h-28 animate-pulse rounded-2xl bg-green-100 dark:bg-night-600" /><div className="h-28 animate-pulse rounded-2xl bg-green-100 dark:bg-night-600" /></div></Shell>

  const t = TONE[a.severity]
  const resolved = a.status === 'resolved'
  let n = 0

  return (
    <Shell onBack={() => nav('/director/alerts')} title="Alert">
      {/* hero */}
      <motion.div {...rise(n++)} className={cn('overflow-hidden rounded-3xl bg-gradient-to-br p-5 text-white shadow-card', resolved ? 'from-green-700 to-green-900' : t.grad)}>
        <div className="flex items-start gap-3">
          <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-white/15">{resolved ? <ShieldCheck className="h-6 w-6" /> : <t.Icon className="h-6 w-6" />}</span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="rounded-full bg-white/20 px-2.5 py-0.5 text-[10px] font-extrabold uppercase tracking-wide">{resolved ? 'Resolved' : t.label}</span>
              {a.status === 'acknowledged' && <span className="rounded-full bg-white/20 px-2.5 py-0.5 text-[10px] font-extrabold uppercase tracking-wide">Being handled</span>}
              <span className="text-[11px] opacity-80">{a.category}</span>
            </div>
            <h1 className="mt-2 text-lg font-extrabold leading-snug">{a.guide.title}</h1>
            <p className="mt-1 text-xs leading-snug opacity-85">{a.title}</p>
          </div>
        </div>
        <div className="mt-4 grid grid-cols-3 gap-2 border-t border-white/20 pt-3 text-center">
          <Stat k="First seen" v={formatDateTime(a.created_at)} />
          <Stat k="Last seen" v={formatDateTime(a.last_seen_at)} />
          <Stat k="Times seen" v={`${a.occurrences}×`} />
        </div>
      </motion.div>

      {/* explanation */}
      <motion.div {...rise(n++)} className={cn(card, 'mt-3')}>
        <p className={h2}>What this means</p><p className="text-sm leading-relaxed text-green-900 dark:text-night-100">{a.guide.what}</p>
        <p className={cn(h2, 'mt-4')}>Why it matters</p><p className="text-sm leading-relaxed text-green-900 dark:text-night-100">{a.guide.why}</p>
      </motion.div>
      <motion.div {...rise(n++)} className={cn(card, 'mt-3')}>
        <p className={h2}>What to do</p>
        <ol className="space-y-2.5">
          {a.guide.do.map((s, i) => (
            <li key={i} className="flex gap-3 text-sm leading-snug text-green-900 dark:text-night-100">
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-green-100 text-xs font-extrabold text-green-800 dark:bg-night-600 dark:text-white">{i + 1}</span><span>{s}</span>
            </li>
          ))}
        </ol>
      </motion.div>

      {/* result of the last action */}
      {report && (
        <motion.div {...rise(0)} className={cn(card, 'mt-3 border-green-300 dark:border-green-500/40')}>
          <p className={h2}>Result</p>
          {report.message && <p className="text-sm text-green-900 dark:text-night-100">{report.message}</p>}
          {typeof report.checked === 'number' && <p className="text-sm font-bold text-green-900 dark:text-white">Checked {report.checked}{typeof report.cleared === 'number' ? ` · ${report.cleared} cleared` : ''}</p>}
          {typeof report.confirmed === 'number' && <p className="text-sm font-bold text-green-900 dark:text-white">{report.confirmed} marked as settled</p>}
          {report.status && <p className="text-sm font-bold text-green-900 dark:text-white">Check now: {report.status}</p>}
          <div className="mt-2 space-y-1.5">
            {report.results?.map((r) => (
              <div key={r.reference} className="rounded-xl bg-green-50 p-2.5 dark:bg-night-600">
                <div className="flex items-center justify-between gap-2"><span className="truncate font-mono text-[11px] text-green-800 dark:text-night-100">{r.reference}</span><span className={cn('shrink-0 rounded-full px-2 py-0.5 text-[10px] font-extrabold uppercase', VERDICT[r.verdict] ?? VERDICT.received)}>{r.verdict.replace('_', ' ')}</span></div>
                <p className="mt-1 text-[11px] leading-snug text-green-700 dark:text-night-200">{r.text}</p>
              </div>
            ))}
          </div>
        </motion.div>
      )}

      {/* evidence */}
      {a.evidence.map((s, i) => (
        <motion.div key={i} {...rise(n++)} className="mt-3">
          <EvidenceCard s={s} selectable={selectable} picked={picked} toggle={(k) => setPicked((p) => { const x = new Set(p); x.has(k) ? x.delete(k) : x.add(k); return x })} go={(h) => nav(h)} />
        </motion.div>
      ))}

      {a.status === 'resolved' && a.resolved_at && <p className="mt-4 flex items-center gap-1.5 text-xs font-semibold text-green-700 dark:text-green-300"><CheckCircle2 className="h-4 w-4" />Resolved {formatDateTime(a.resolved_at)}</p>}
      <div className="h-36" />

      {/* actions, pinned to the bottom */}
      {!resolved && (
        <div className="fixed inset-x-0 bottom-0 z-30 border-t border-green-100 bg-white/95 px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-3 backdrop-blur dark:border-night-500 dark:bg-night-800/95">
          <div className="mx-auto max-w-lg space-y-2">
            {a.actions.map((x) => {
              const need = x.needs_selection
              const disabled = need && picked.size === 0
              return (
                <div key={x.key}>
                  <FlowButton variant={x.primary ? 'primary' : 'ghost'} loading={act.isPending && act.variables?.key === x.key} disabled={disabled}
                    onClick={() => act.mutate({ key: x.key, references: need ? [...picked] : undefined })}>
                    {x.primary ? <RefreshCw className="h-4 w-4" /> : <Check className="h-4 w-4" />}{x.label}{need && picked.size ? ` (${picked.size})` : ''}
                  </FlowButton>
                  {x.hint && <p className="mt-1 px-1 text-center text-[11px] text-green-600 dark:text-night-300">{x.hint}</p>}
                </div>
              )
            })}
            <div className="grid grid-cols-2 gap-2">
              <FlowButton variant="ghost" disabled={a.status !== 'open'} loading={status.isPending && status.variables === 'acknowledge'} onClick={() => status.mutate('acknowledge')}>{a.status === 'acknowledged' ? 'Acknowledged' : 'I am on it'}</FlowButton>
              <FlowButton variant="ghost" loading={status.isPending && status.variables === 'resolve'} onClick={() => status.mutate('resolve')}>Mark resolved</FlowButton>
            </div>
          </div>
        </div>
      )}
    </Shell>
  )
}

function Shell({ children, onBack, title = 'Alert' }: { children: React.ReactNode; onBack: () => void; title?: string }) {
  return (
    <div className="min-h-dvh bg-green-50 dark:bg-night-800">
      <header className="sticky top-0 z-20 flex items-center gap-3 bg-green-50/95 px-4 py-3 backdrop-blur dark:bg-night-800/95" style={{ paddingTop: 'max(0.75rem, env(safe-area-inset-top))' }}>
        <button onClick={onBack} aria-label="Back" className="flex h-9 w-9 items-center justify-center rounded-full border border-green-100 bg-white active:scale-95 transition-transform dark:border-night-500 dark:bg-night-700"><ArrowLeft className="h-4 w-4 text-green-700 dark:text-night-100" /></button>
        <h1 className="text-lg font-extrabold text-green-900 dark:text-white">{title}</h1>
      </header>
      <main className="mx-auto max-w-lg px-4 pb-6">{children}</main>
    </div>
  )
}

const Stat = ({ k, v }: { k: string; v: string }) => <div><p className="text-[10px] font-bold uppercase tracking-wide opacity-70">{k}</p><p className="mt-0.5 text-xs font-extrabold leading-tight">{v}</p></div>

function EvidenceCard({ s, selectable, picked, toggle, go }: { s: Section; selectable: boolean; picked: Set<string>; toggle: (k: string) => void; go: (href: string) => void }) {
  if (s.kind === 'note') return <div className={card}><p className={h2}>{s.title}</p><p className="text-sm leading-relaxed text-green-900 dark:text-night-100">{s.text}</p></div>
  if (s.kind === 'link') return <div className={card}><p className={h2}>{s.title}</p><FlowButton variant="ghost" onClick={() => go(s.href)}>{s.label}<ChevronRight className="h-4 w-4" /></FlowButton></div>
  if (s.kind === 'kv') {
    return (
      <div className={card}>
        <p className={h2}>{s.title}</p>
        <dl className="divide-y divide-green-50 dark:divide-night-600">
          {s.rows.map((r) => <div key={r.k} className="flex justify-between gap-4 py-2 text-sm"><dt className="capitalize text-green-600 dark:text-night-300">{r.k}</dt><dd className="min-w-0 break-words text-right font-bold text-green-900 dark:text-white">{String(r.v ?? '—')}</dd></div>)}
        </dl>
        {s.note && <p className="mt-3 rounded-xl bg-amber-50 p-3 text-xs font-semibold leading-relaxed text-amber-900 dark:bg-amber-500/10 dark:text-amber-200">{s.note}</p>}
      </div>
    )
  }
  if (s.kind === 'groups') {
    return (
      <div className="space-y-3">
        <p className={cn(h2, 'px-1')}>{s.title}</p>
        {s.groups.map((g, gi) => (
          <div key={gi} className={card}>
            <p className="text-sm font-extrabold text-green-900 dark:text-white">{g.title}</p>
            {g.note && <p className="mt-0.5 text-xs text-green-600 dark:text-night-300">{g.note}</p>}
            <div className="mt-2 divide-y divide-green-50 dark:divide-night-600">
              {g.items.map((it, ii) => (
                <button key={ii} disabled={!it.href} onClick={() => it.href && go(it.href)} className="flex w-full items-center gap-3 py-2.5 text-left disabled:cursor-default">
                  <span className="min-w-0 flex-1"><span className="block truncate text-sm font-bold text-green-900 dark:text-white">{it.label}</span><span className="block truncate text-[11px] text-green-600 dark:text-night-300">{it.sub}{it.extra ? ` · ${it.extra}` : ''}</span></span>
                  {it.href && <ChevronRight className="h-4 w-4 shrink-0 text-green-400" />}
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>
    )
  }
  // table: shown as cards so it reads on a phone; rows can be ticked when the page offers "mark as settled"
  const keyIdx = Math.max(0, s.columns.findIndex((c) => c.toLowerCase() === (s.key ?? '').toLowerCase()))
  return (
    <div>
      <div className="mb-2 flex items-center justify-between px-1"><p className={h2 + ' mb-0'}>{s.title}</p>
        {selectable && s.rows.length > 0 && <button className="text-xs font-bold text-green-700 dark:text-night-100" onClick={() => s.rows.forEach((r) => { const k = String(r[keyIdx]); if (!picked.has(k)) toggle(k) })}>Select all</button>}</div>
      {s.note && <p className="mb-2 px-1 text-[11px] leading-snug text-green-600 dark:text-night-300">{s.note}</p>}
      {s.rows.length === 0 && <div className={card}><p className="text-sm text-green-700 dark:text-night-200">Nothing listed.</p></div>}
      <div className="space-y-2">
        {s.rows.map((r) => {
          const k = String(r[keyIdx]); const on = picked.has(k)
          return (
            <button key={k} disabled={!selectable} onClick={() => toggle(k)} className={cn(card, 'flex w-full items-start gap-3 text-left transition-colors', on && 'border-green-500 bg-green-50 dark:bg-green-900/20')}>
              {selectable && <span className={cn('mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-md border-2', on ? 'border-green-600 bg-green-600 text-white' : 'border-green-300 dark:border-night-400')}>{on && <Check className="h-3.5 w-3.5" strokeWidth={3.5} />}</span>}
              <div className="min-w-0 flex-1">
                <p className="truncate font-mono text-xs font-bold text-green-900 dark:text-white">{String(r[keyIdx])}</p>
                <div className="mt-1 grid grid-cols-2 gap-x-3 gap-y-0.5">
                  {s.columns.map((c, ci) => ci === keyIdx ? null : <p key={c} className="text-[11px] text-green-600 dark:text-night-300"><span className="opacity-70">{c}: </span><span className="font-bold text-green-800 dark:text-night-100">{String(r[ci])}</span></p>)}
                </div>
              </div>
            </button>
          )
        })}
      </div>
      {selectable && <p className="mt-2 flex items-center gap-1.5 px-1 text-[11px] text-green-600 dark:text-night-300"><Clock className="h-3.5 w-3.5" />Tick the ones you saw on your Monnify settlement statement, then press Mark as settled.</p>}
    </div>
  )
}
