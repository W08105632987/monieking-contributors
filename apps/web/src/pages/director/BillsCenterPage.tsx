import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { AlertTriangle, ArrowLeft, CheckCircle2, ChevronDown, Clock, FileUp, RefreshCw, Search, ShieldAlert, Wallet } from 'lucide-react'
import toast from '@/lib/notify'
import { getErrorMessage } from '@/lib/api'
import { formatNaira } from '@/lib/utils'
import {
  CenterPayment, Finding, useCenterActions, useCenterOverview, useCenterPayment, useCenterQueue, useCenterRun, useCenterRuns, useCenterSearch, useIncident, useIncidentActions, useIncidents, useWalletEvents,
} from '@/hooks/useBillsCenter'

const card = 'rounded-2xl border border-green-100 bg-white p-4 shadow-card dark:border-night-500 dark:bg-night-700'
const input = 'w-full rounded-xl border border-green-200 bg-white px-3 py-2 text-sm text-green-950 outline-none focus:border-green-500 dark:border-night-500 dark:bg-night-600 dark:text-white'
const btn = 'rounded-xl bg-green-600 px-4 py-2 text-sm font-bold text-white disabled:opacity-50'
const ghost = 'rounded-xl bg-green-100 px-4 py-2 text-sm font-bold text-green-900 disabled:opacity-50 dark:bg-night-600 dark:text-white'
const danger = 'rounded-xl bg-red-600 px-4 py-2 text-sm font-bold text-white disabled:opacity-50'
const h = 'text-sm font-extrabold text-green-950 dark:text-white'
const sub = 'text-[11px] text-green-600 dark:text-night-300'
const money = (k: number | null | undefined) => (k == null ? '—' : formatNaira(k))
const when = (iso: string | null | undefined) => (iso ? iso.slice(0, 16).replace('T', ' ') : '—')
const SUPPLIER: Record<string, string> = { monnify: 'Monnify', vtu: 'GYKDATASUB' }
const KIND: Record<string, string> = {
  completed_no_debit: 'Delivered, Monnify never charged us', failed_not_reversed: 'Customer refunded, Monnify has not refunded us',
  delivered_but_reversed: 'Monnify reversed a payment we marked successful', amount_mismatch: 'Amount differs', stuck_debited: 'Money gone, still pending', unmatched_debit: 'Wallet debit that is not a bill payment',
}
const tone = { high: 'border-red-300 bg-red-50 dark:border-red-500/40 dark:bg-red-950/30', medium: 'border-amber-300 bg-amber-50 dark:border-amber-500/40 dark:bg-amber-950/20', info: 'border-green-100 bg-white dark:border-night-500 dark:bg-night-700' } as const

const ago = (m: number | null) => (m == null ? '—' : m < 60 ? `${m} min` : m < 1440 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${Math.floor(m / 1440)} d`)

function Tile({ label, value, note, bad }: { label: string; value: string; note?: string; bad?: boolean }) {
  return (
    <div className={card}>
      <p className={sub}>{label}</p>
      <p className={`text-xl font-extrabold tabular-nums ${bad ? 'text-red-600' : 'text-green-950 dark:text-white'}`}>{value}</p>
      {note && <p className={sub}>{note}</p>}
    </div>
  )
}

/** One payment: what happened, in order, and the three things a director can decide. */
function PaymentPanel({ id, onClose }: { id: string; onClose: () => void }) {
  const { data, isError, error } = useCenterPayment(id)
  const act = useCenterActions()
  const [mode, setMode] = useState<null | 'refund' | 'complete'>(null)
  const [note, setNote] = useState(''); const [ref, setRef] = useState('')
  if (isError) return <p className="text-sm text-red-600">{getErrorMessage(error)}</p>
  if (!data) return <p className={sub}>Loading…</p>
  const pending = data.status === 'pending'
  const fail = (e: unknown) => toast.error(getErrorMessage(e))
  const finish = (msg: string) => () => { toast.success(msg); setMode(null); setNote(''); setRef('') }
  return (
    <div className="space-y-3 rounded-2xl border border-green-200 bg-green-50/60 p-3 dark:border-night-500 dark:bg-night-800">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className={h}>{data.biller} · {data.product} · {money(data.amount_kobo)}</p>
          <p className={sub}>{data.customer_name ?? 'Customer'} {data.customer_phone ? `· ${data.customer_phone}` : ''} · to {data.target} · {SUPPLIER[data.provider] ?? data.provider}</p>
          <p className={sub}>Our id {data.id}{data.monnify_reference ? ` · Monnify ${data.monnify_reference}` : ''}{data.supplier_reference ? ` · supplier ${data.supplier_reference}` : ''}</p>
        </div>
        <button onClick={onClose} className="shrink-0 text-xs font-bold text-green-700 dark:text-night-200">Close</button>
      </div>
      {data.failure_reason && <p className="rounded-lg bg-white p-2 text-xs text-green-900 dark:bg-night-700 dark:text-night-100">Customer is told: {data.failure_reason}</p>}
      <ol className="space-y-1 border-l-2 border-green-200 pl-3 dark:border-night-500">
        {data.timeline.map((t, i) => <li key={i} className="text-xs text-green-950 dark:text-white"><span className={sub}>{when(t.at)}</span> · {t.what}</li>)}
      </ol>
      {data.monnify_wallet.length === 0 && data.provider === 'monnify' && <p className={sub}>No Monnify wallet entry is linked to this payment yet.</p>}

      {pending && !mode && (
        <div className="flex flex-wrap gap-2">
          <button className={btn} disabled={act.recheck.isPending} onClick={() => act.recheck.mutate(id, { onSuccess: () => toast.success('Checked with the supplier'), onError: fail })}>
            <RefreshCw className="mr-1 inline h-3.5 w-3.5" />Check with supplier now
          </button>
          <button className={ghost} onClick={() => setMode('complete')}>It was delivered</button>
          <button className={ghost} onClick={() => setMode('refund')}>It was not delivered: refund</button>
        </div>
      )}
      {pending && mode && (
        <div className="space-y-2">
          <p className="text-xs font-bold text-red-700 dark:text-red-300">
            {mode === 'refund' ? 'Refunds the customer now. If the supplier actually delivered, that money is lost to us. Only do this once the supplier has confirmed it failed.'
              : 'Marks it as delivered and keeps the customer charged. Only do this once the supplier has confirmed it.'}
          </p>
          {mode === 'complete' && <input className={input} placeholder="Supplier reference (optional)" value={ref} onChange={(e) => setRef(e.target.value)} />}
          <textarea className={input} rows={2} placeholder="Why? (recorded against your name, at least 10 characters)" value={note} onChange={(e) => setNote(e.target.value)} />
          <div className="flex gap-2">
            <button className={mode === 'refund' ? danger : btn} disabled={note.trim().length < 10 || act.refund.isPending || act.complete.isPending}
              onClick={() => mode === 'refund'
                ? act.refund.mutate({ id, note }, { onSuccess: finish('Customer refunded'), onError: fail })
                : act.complete.mutate({ id, note, supplier_reference: ref }, { onSuccess: finish('Marked as delivered'), onError: fail })}>
              {mode === 'refund' ? 'Refund the customer' : 'Mark as delivered'}
            </button>
            <button className={ghost} onClick={() => setMode(null)}>Cancel</button>
          </div>
        </div>
      )}
    </div>
  )
}

function PaymentRow({ p, open, onToggle }: { p: CenterPayment; open: boolean; onToggle: () => void }) {
  const state = p.status === 'pending' ? (p.never_sent ? 'Never sent' : p.needs_review ? 'Needs a person' : 'Pending') : p.status
  const color = p.status === 'failed' ? 'text-red-600' : p.status === 'completed' ? 'text-green-700' : p.needs_review || p.never_sent ? 'text-red-600' : 'text-amber-600'
  return (
    <div className="space-y-2">
      <button onClick={onToggle} className="flex w-full items-center justify-between gap-2 rounded-xl bg-green-50 p-2.5 text-left dark:bg-night-600">
        <span className="min-w-0">
          <span className="block truncate text-xs font-bold text-green-950 dark:text-white">{p.biller} · {p.target} · {money(p.amount_kobo)}</span>
          <span className={sub}>{p.customer_name ?? 'Customer'} · {SUPPLIER[p.provider] ?? p.provider} · {when(p.created_at)} · {ago(p.age_minutes)} ago</span>
        </span>
        <span className="flex shrink-0 items-center gap-1"><span className={`text-[11px] font-extrabold uppercase ${color}`}>{state}</span><ChevronDown className={`h-4 w-4 transition-transform ${open ? 'rotate-180' : ''}`} /></span>
      </button>
      {open && <PaymentPanel id={p.id} onClose={onToggle} />}
    </div>
  )
}

function OverviewTab({ go }: { go: (t: Tab) => void }) {
  const { data, isError, error } = useCenterOverview()
  if (isError) return <p className="text-sm text-red-600">{getErrorMessage(error)}</p>
  if (!data) return <p className="py-10 text-center text-sm text-green-600">Loading…</p>
  const p = data.pending; const w = data.wallets; const rec = data.reconciliation
  const stale = !data.wallet_events.last_webhook_at
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-2">
        <button onClick={() => go('queue')} className="text-left"><Tile label="Pending payments" value={String(p.count)} bad={p.needs_review + p.never_sent + p.refund_on_hold > 0}
          note={p.count ? `Oldest ${ago(p.oldest_minutes)}${p.needs_review ? ` · ${p.needs_review} need a person` : ''}` : 'Nothing waiting'} /></button>
        <Tile label="Refunds on hold" value={String(p.refund_on_hold)} bad={p.refund_on_hold > 0} note={p.refund_on_hold ? 'Customer money could not be returned automatically' : 'None'} />
        <Tile label="Sales, last 24 h" value={money(data.money_24h.sales_kobo)} note={`${data.money_24h.completed} completed`} />
        <Tile label="Earned, last 24 h" value={money(data.money_24h.commission_kobo + data.money_24h.markup_kobo)} note={`Commission ${money(data.money_24h.commission_kobo)} · markup ${money(data.money_24h.markup_kobo)}`} />
      </div>

      <div className={card}>
        <p className={`${h} mb-2`}>Suppliers, last 24 hours</p>
        {Object.keys(data.suppliers_24h).length === 0 && <p className={sub}>No purchases yet.</p>}
        {Object.entries(data.suppliers_24h).map(([k, s]) => (
          <div key={k} className="mb-1 flex items-center justify-between rounded-xl bg-green-50 p-2 text-xs dark:bg-night-600">
            <span className="font-bold text-green-950 dark:text-white">{SUPPLIER[k] ?? k}</span>
            <span className="tabular-nums text-green-900 dark:text-night-100">{s.completed} ok · {s.failed} failed · {s.pending} pending · <b className={s.success_rate != null && s.success_rate < 80 ? 'text-red-600' : ''}>{s.success_rate == null ? 'no rate yet' : `${s.success_rate}%`}</b></span>
          </div>))}
      </div>

      <div className="grid grid-cols-2 gap-2">
        <Tile label="Monnify wallet" value={w.monnify.reachable ? money(w.monnify.available_kobo) : 'Unreachable'} bad={!w.monnify.reachable} note="Pays for every airtime, data and bill" />
        <Tile label="GYKDATASUB wallet" value={w.gyk.reachable ? money(w.gyk.balance_kobo) : 'Not connected'} bad={false} note="Backup airtime and VTU data" />
      </div>

      <div className={`${card} ${stale ? 'border-amber-300' : ''}`}>
        <p className={h}><Wallet className="mr-1 inline h-4 w-4" />Monnify wallet feed</p>
        {stale
          ? <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">Nothing received yet. In Monnify, Developers → Webhook URLs, add <b>/api/v1/webhooks/monnify/wallet</b> for wallet activity and low balance. Until then reconciliation has nothing to compare, or you can upload a statement in the Wallet tab.</p>
          : <p className={sub}>Last event {when(data.wallet_events.last_webhook_at)} · {data.wallet_events.count_24h} in the last 24 hours</p>}
      </div>

      <button onClick={() => go('reconcile')} className={`${card} block w-full text-left`}>
        <p className={h}>{rec?.summary.balanced ? <CheckCircle2 className="mr-1 inline h-4 w-4 text-green-600" /> : <ShieldAlert className="mr-1 inline h-4 w-4 text-amber-600" />}Last reconciliation</p>
        {rec ? <p className={sub}>{rec.period_start} to {rec.period_end}, run {when(rec.ran_at)}: {rec.summary.counts.high} serious · {rec.summary.counts.medium} to check · {rec.summary.matched} matched</p>
          : <p className={sub}>Not run yet. Tap to run one.</p>}
      </button>

      <div className="flex flex-wrap gap-2 text-xs font-bold">
        <Link to="/director/monnify" className={ghost}>Monnify center</Link>
        <Link to="/director/bills-control" className={ghost}>Settings and suppliers</Link>
        <Link to="/director/bills-pricing" className={ghost}>Pricing</Link>
      </div>
    </div>
  )
}

function QueueTab() {
  const { data, isError, error } = useCenterQueue(); const [open, setOpen] = useState<string | null>(null)
  if (isError) return <p className="text-sm text-red-600">{getErrorMessage(error)}</p>
  if (!data) return <p className="py-10 text-center text-sm text-green-600">Loading…</p>
  return (
    <div className="space-y-2">
      <p className={sub}>Everything that has not finished. The app re-checks these on its own every two minutes; open one to see exactly what happened and decide.</p>
      {data.length === 0 && <div className={`${card} text-center`}><CheckCircle2 className="mx-auto mb-1 h-6 w-6 text-green-600" /><p className={h}>Nothing is waiting</p></div>}
      {data.map((p) => <PaymentRow key={p.id} p={p} open={open === p.id} onToggle={() => setOpen(open === p.id ? null : p.id)} />)}
    </div>
  )
}

function FindTab() {
  const [q, setQ] = useState(''); const [open, setOpen] = useState<string | null>(null)
  const { data, isFetching } = useCenterSearch(q)
  return (
    <div className="space-y-2">
      <div className="relative"><Search className="absolute left-3 top-2.5 h-4 w-4 text-green-500" /><input className={`${input} pl-9`} placeholder="Phone, customer name, payment id or any reference" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      {q.trim().length < 3 && <p className={sub}>Type at least 3 characters.</p>}
      {isFetching && <p className={sub}>Searching…</p>}
      {data?.length === 0 && <p className={sub}>No payment matches.</p>}
      {data?.map((p) => <PaymentRow key={p.id} p={p} open={open === p.id} onToggle={() => setOpen(open === p.id ? null : p.id)} />)}
    </div>
  )
}

function FindingCard({ f, onOpen }: { f: Finding; onOpen: (id: string) => void }) {
  const act = useCenterActions(); const [show, setShow] = useState(false); const [note, setNote] = useState('')
  return (
    <div className={`rounded-2xl border p-3 ${tone[f.severity]} ${f.acknowledged ? 'opacity-60' : ''}`}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0"><p className="text-xs font-extrabold text-green-950 dark:text-white">{KIND[f.kind] ?? f.kind}</p><p className="text-xs text-green-900 dark:text-night-100">{f.detail}</p>
          <p className={sub}>{f.reference ? `Ref ${f.reference} · ` : ''}{f.request_id ? `payment ${f.request_id.slice(0, 8)}` : 'no payment linked'}</p></div>
        <span className="shrink-0 text-sm font-extrabold tabular-nums">{money(f.amount_kobo)}</span>
      </div>
      {f.acknowledged ? <p className={`${sub} mt-1`}>Closed: {f.ack_note}</p> : (
        <div className="mt-2 space-y-2">
          <div className="flex gap-3 text-xs font-bold text-green-700 dark:text-night-200">
            {f.request_id && <button onClick={() => onOpen(f.request_id!)}>Open payment</button>}
            <button onClick={() => setShow(!show)}>{show ? 'Cancel' : 'Close with a note'}</button>
          </div>
          {show && <div className="flex gap-2"><input className={input} placeholder="What was done? (e.g. Monnify reversed it on 29 Nov)" value={note} onChange={(e) => setNote(e.target.value)} />
            <button className={btn} disabled={note.trim().length < 5 || act.acknowledge.isPending} onClick={() => act.acknowledge.mutate({ key: f.key, kind: f.kind, note }, { onSuccess: () => { toast.success('Closed'); setShow(false) }, onError: (e) => toast.error(getErrorMessage(e)) })}>Close</button></div>}
        </div>)}
    </div>
  )
}

const ymd = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10)

function ReconcileTab() {
  const act = useCenterActions(); const runs = useCenterRuns()
  const today = new Date(); const yest = new Date(today.getTime() - 86400000)
  const [start, setStart] = useState(ymd(yest)); const [end, setEnd] = useState(ymd(today))
  const [picked, setPicked] = useState<string | null>(null); const [open, setOpen] = useState<string | null>(null)
  const saved = useCenterRun(picked)
  const live = act.reconcile.data
  const result = picked ? saved.data : live
  const findings = useMemo(() => (result?.findings ?? []), [result])
  return (
    <div className="space-y-3">
      <div className={card}>
        <p className={`${h} mb-1`}>Do our payments match the Monnify wallet?</p>
        <p className={`${sub} mb-2`}>Every payment is matched to the wallet debit it caused, and every failure to the refund Monnify should have returned. Anything that does not match is listed below with the money at stake.</p>
        <div className="flex flex-wrap items-end gap-2">
          <label className={sub}>From<input type="date" className={input} value={start} max={end} onChange={(e) => setStart(e.target.value)} /></label>
          <label className={sub}>To<input type="date" className={input} value={end} min={start} max={ymd(today)} onChange={(e) => setEnd(e.target.value)} /></label>
          <button className={btn} disabled={act.reconcile.isPending} onClick={() => { setPicked(null); act.reconcile.mutate({ start, end }, { onError: (e) => toast.error(getErrorMessage(e)) }) }}>{act.reconcile.isPending ? 'Checking…' : 'Run'}</button>
        </div>
        {(runs.data?.length ?? 0) > 0 && <div className="mt-2 flex flex-wrap gap-1.5">{runs.data!.slice(0, 8).map((r) => (
          <button key={r.id} onClick={() => setPicked(picked === r.id ? null : r.id)} className={`rounded-full px-2.5 py-1 text-[11px] font-bold ${picked === r.id ? 'bg-green-600 text-white' : 'bg-green-100 text-green-900 dark:bg-night-600 dark:text-white'}`}>
            {r.period_end}{r.summary.counts.high ? ` · ${r.summary.counts.high}!` : ' · ok'}</button>))}</div>}
      </div>

      {result && (<>
        <div className={`${card} ${result.summary.balanced ? 'border-green-400' : result.summary.wallet_events === 0 ? 'border-amber-300' : 'border-red-300'}`}>
          <p className={h}>{result.summary.wallet_events === 0 ? <><AlertTriangle className="mr-1 inline h-4 w-4 text-amber-600" />Nothing to compare against yet</>
            : result.summary.balanced ? <><CheckCircle2 className="mr-1 inline h-4 w-4 text-green-600" />Balanced</> : <><ShieldAlert className="mr-1 inline h-4 w-4 text-red-600" />Does not balance</>}</p>
          <p className={sub}>{result.summary.requests} Monnify payments · {result.summary.matched} matched to a wallet debit · wallet debits {money(result.summary.wallet_debits_kobo)} against {money(result.summary.expected_debits_kobo)} expected</p>
          <p className={sub}>Wallet feed covers {when(result.summary.coverage_from)} to {when(result.summary.coverage_to)}. Payments outside that span are not judged.</p>
        </div>
        {findings.length === 0 && result.summary.wallet_events > 0 && <p className={sub}>No findings.</p>}
        {findings.map((f) => <div key={f.key} className="space-y-2"><FindingCard f={f} onOpen={(id) => setOpen(open === id ? null : id)} />{open && open === f.request_id && <PaymentPanel id={open} onClose={() => setOpen(null)} />}</div>)}
      </>)}
    </div>
  )
}

function WalletTab() {
  const [direction, setDirection] = useState(''); const [matched, setMatched] = useState(''); const [page, setPage] = useState(0)
  const { data } = useWalletEvents(direction, matched, page); const act = useCenterActions()
  return (
    <div className="space-y-3">
      <div className={card}>
        <p className={`${h} mb-1`}><FileUp className="mr-1 inline h-4 w-4" />Upload a Monnify statement</p>
        <p className={`${sub} mb-2`}>Monnify dashboard → Balances → Download Statement (CSV). It fills in history from before the live feed started, and is safe to upload twice.</p>
        <input type="file" accept=".csv,text/csv" className="text-xs" disabled={act.importStatement.isPending}
          onChange={(e) => { const f = e.target.files?.[0]; if (f) act.importStatement.mutate(f, { onSuccess: (r) => toast.success(`${r.new} new lines added (${r.already_known} already known${r.problem_count ? `, ${r.problem_count} skipped` : ''})`), onError: (er) => toast.error(getErrorMessage(er)) }); e.target.value = '' }} />
        {act.importStatement.data && act.importStatement.data.problems.length > 0 && <ul className="mt-2 list-disc pl-4 text-[11px] text-amber-700 dark:text-amber-300">{act.importStatement.data.problems.map((p, i) => <li key={i}>{p}</li>)}</ul>}
      </div>
      <div className="grid grid-cols-2 gap-2">
        <select className={input} value={direction} onChange={(e) => { setDirection(e.target.value); setPage(0) }}><option value="">Debits and credits</option><option value="debit">Debits only</option><option value="credit">Credits only</option></select>
        <select className={input} value={matched} onChange={(e) => { setMatched(e.target.value); setPage(0) }}><option value="">Linked or not</option><option value="yes">Linked to a payment</option><option value="no">Not linked</option></select>
      </div>
      <div className="space-y-1">
        {(data?.items ?? []).map((e) => (
          <div key={e.id} className="rounded-xl bg-green-50 p-2 text-xs dark:bg-night-600">
            <div className="flex justify-between gap-2"><span className="truncate font-bold text-green-950 dark:text-white">{e.direction === 'debit' ? 'Debit' : e.direction === 'credit' ? 'Credit' : 'Activity'} · {e.reference ?? 'no reference'}</span><span className={`tabular-nums font-extrabold ${e.direction === 'debit' ? 'text-red-600' : 'text-green-700'}`}>{e.direction === 'debit' ? '−' : '+'}{money(e.amount_kobo)}</span></div>
            <p className={sub}>{when(e.at)} · {e.source}{e.balance_after_kobo != null ? ` · balance ${money(e.balance_after_kobo)}` : ''}{e.request_id ? ` · payment ${e.request_id.slice(0, 8)} (${e.match_kind})` : ''}{e.narration ? ` · ${e.narration}` : ''}</p>
          </div>))}
        {data && data.items.length === 0 && <p className={sub}>No wallet events yet.</p>}
      </div>
      {data && data.total > 50 && <div className="flex items-center justify-between text-xs"><button className="font-bold text-green-700 disabled:opacity-40" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button><span>{page * 50 + 1}–{Math.min(data.total, page * 50 + 50)} of {data.total}</span><button className="font-bold text-green-700 disabled:opacity-40" disabled={(page + 1) * 50 >= data.total} onClick={() => setPage(page + 1)}>Next</button></div>}
    </div>
  )
}

function IncidentPanel({ id }: { id: string }) {
  const { data, isError, error } = useIncident(id); const act = useIncidentActions()
  const [pick, setPick] = useState<Record<string, 'delivered' | 'refund'>>({}); const [note, setNote] = useState(''); const [preview, setPreview] = useState<string | null>(null)
  if (isError) return <p className="text-sm text-red-600">{getErrorMessage(error)}</p>
  if (!data) return <p className="py-4 text-center text-sm text-green-600">Loading…</p>
  const open = data.payments.filter((p) => p.status === 'pending')
  const setAll = (d: 'delivered' | 'refund' | null) => setPick(d ? Object.fromEntries(open.map((p) => [p.id, d])) : {})
  const items = Object.entries(pick).map(([id, decision]) => ({ id, decision }))
  const run = (dry: boolean) => act.bulk.mutate({ id, note, dry_run: dry, items }, {
    onSuccess: (r) => { const t = Object.entries(r.summary).map(([k, v]) => `${v} ${k.replace('_', ' ')}`).join(', '); setPreview(dry ? `Preview: ${t}. Nothing has been changed yet.` : null); if (!dry) { toast.success(`Done: ${t}`); setPick({}) } },
    onError: (e) => toast.error(getErrorMessage(e)),
  })
  const f = data.forensics
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-2">
        <Tile label="Caught in it" value={String(data.caught)} note={`${data.still_pending} still pending`} bad={data.still_pending > 0} />
        <Tile label="Supplier's history" value={data.history_lossy == null ? 'Not checked' : data.history_lossy ? 'LOST ROWS' : 'Complete'} note={`${data.anchors_checked} known deliveries checked, ${data.anchors_missing} missing`} bad={data.history_lossy === true} />
      </div>
      <p className={sub}>Hint only for your call to the supplier: {f.pending_with_vend_sent} pending purchases were sent, worth {money(f.pending_cost_kobo)} at supplier cost{f.balance_drop_kobo != null ? `; their balance fell ${money(f.balance_drop_kobo)} around the outage (top-ups and other sales distort this)` : ''}.</p>
      <div className="flex flex-wrap gap-2">
        <button className={ghost} onClick={() => act.downloadCsv(id)}>Download list (CSV)</button>
        <button className={ghost} onClick={() => setAll('refund')}>Select all: refund</button>
        <button className={ghost} onClick={() => setAll('delivered')}>Select all: delivered</button>
        <button className={ghost} onClick={() => setAll(null)}>Clear</button>
      </div>
      <div className="max-h-96 space-y-1.5 overflow-y-auto">
        {data.payments.map((p) => (
          <div key={p.id} className="flex items-center justify-between gap-2 rounded-xl bg-green-50 p-2.5 dark:bg-night-600">
            <span className="min-w-0"><span className="block truncate text-xs font-bold text-green-950 dark:text-white">{p.phone} · {money(p.amount_kobo)}</span><span className={sub}>{when(p.created_at)} · {p.status}</span></span>
            {p.status === 'pending' ? (
              <select value={pick[p.id] ?? ''} onChange={(e) => setPick((x) => { const n = { ...x }; if (e.target.value) n[p.id] = e.target.value as 'delivered' | 'refund'; else delete n[p.id]; return n })} className="rounded-lg border border-green-200 bg-white px-2 py-1 text-xs dark:border-night-500 dark:bg-night-700 dark:text-white">
                <option value="">Undecided</option><option value="delivered">Delivered</option><option value="refund">Refund</option></select>
            ) : <span className="text-[11px] font-bold uppercase text-green-700">{p.status}</span>}
          </div>))}
      </div>
      {items.length > 0 && (
        <div className="space-y-2">
          <textarea value={note} onChange={(e) => { setNote(e.target.value); setPreview(null) }} rows={2} placeholder="Why (for example: checked GYK's statement with their support on 2 Dec)" className={input} />
          {preview && <p className="rounded-xl bg-amber-50 p-2 text-xs font-bold text-amber-800">{preview}</p>}
          <div className="flex gap-2">
            <button className={ghost} disabled={note.trim().length < 10 || act.bulk.isPending} onClick={() => run(true)}>Preview {items.length}</button>
            <button className={btn} disabled={!preview || note.trim().length < 10 || act.bulk.isPending} onClick={() => run(false)}>Apply {items.length}</button>
          </div>
        </div>)}
      {data.closed_at && !data.resolved_at && data.still_pending === 0 && (
        <button className={btn} onClick={() => act.markResolved.mutate({ id, note: 'All payments decided' }, { onSuccess: () => toast.success('Incident closed'), onError: (e) => toast.error(getErrorMessage(e)) })}>Mark incident resolved</button>)}
    </div>
  )
}

function IncidentsTab() {
  const { data, isError, error } = useIncidents(); const [open, setOpen] = useState<string | null>(null)
  if (isError) return <p className="text-sm text-red-600">{getErrorMessage(error)}</p>
  if (!data) return <p className="py-10 text-center text-sm text-green-600">Loading…</p>
  if (!data.length) return <div className={card}><p className={h}>No supplier incidents</p><p className={sub}>If a supplier's platform breaks, it is paused automatically and listed here with everything that was caught in it.</p></div>
  return (
    <div className="space-y-2">
      {data.map((i) => (
        <div key={i.id} className={card}>
          <button className="flex w-full items-center justify-between gap-2 text-left" onClick={() => setOpen(open === i.id ? null : i.id)}>
            <span><span className={h}>{SUPPLIER[i.supplier] ?? i.supplier} · {when(i.opened_at)}</span><span className={`block ${sub}`}>{i.closed_at ? `Back ${when(i.closed_at)}` : 'STILL PAUSED'} · {i.caught} caught · {i.still_pending} pending{i.resolved_at ? ' · resolved' : ''}</span></span>
            <ChevronDown className={`h-4 w-4 ${open === i.id ? 'rotate-180' : ''}`} />
          </button>
          {open === i.id && <div className="mt-3"><IncidentPanel id={i.id} /></div>}
        </div>))}
    </div>
  )
}

type Tab = 'overview' | 'queue' | 'incidents' | 'find' | 'reconcile' | 'wallet'

export default function BillsCenterPage() {
  const nav = useNavigate(); const [tab, setTab] = useState<Tab>('overview')
  const { data: queue } = useCenterQueue(); const { data: ov } = useCenterOverview()
  const attention = (queue ?? []).filter((p) => p.needs_review || p.never_sent).length
  const tabs: [Tab, string, string?][] = [['overview', 'Overview'], ['queue', 'Needs attention', queue?.length ? String(queue.length) : undefined], ['incidents', 'Incidents'], ['find', 'Find'], ['reconcile', 'Reconcile'], ['wallet', 'Wallet']]
  return (
    <div className="min-h-dvh bg-green-50/40 px-4 pb-28 pt-6 dark:bg-night-800">
      <div className="mx-auto max-w-3xl space-y-4">
        <button onClick={() => nav(-1)} aria-label="Back" className="flex h-9 w-9 items-center justify-center rounded-full bg-green-100 dark:bg-night-600"><ArrowLeft className="h-4 w-4" /></button>
        <div>
          <h1 className="text-2xl font-extrabold text-green-950 dark:text-white">Bills center</h1>
          <p className={sub}>Airtime, data and bill payments: health, stuck payments, reconciliation with Monnify, and the full story of any payment.</p>
        </div>
        {ov?.active_incident && <button onClick={() => setTab('incidents')} className="flex w-full items-center gap-2 rounded-2xl border border-red-400 bg-red-100 p-3 text-left text-xs font-bold text-red-900 dark:border-red-500/50 dark:bg-red-950/40 dark:text-red-100"><ShieldAlert className="h-4 w-4" />{SUPPLIER[ov.active_incident.supplier] ?? ov.active_incident.supplier} is paused automatically since {when(ov.active_incident.opened_at)}. New sales to it are refused. Tap for details.</button>}
        {attention > 0 && <button onClick={() => setTab('queue')} className="flex w-full items-center gap-2 rounded-2xl border border-red-300 bg-red-50 p-3 text-left text-xs font-bold text-red-800 dark:border-red-500/40 dark:bg-red-950/30 dark:text-red-200"><Clock className="h-4 w-4" />{attention} payment{attention > 1 ? 's need' : ' needs'} a person. Tap to review.</button>}
        <div className="flex gap-1.5 overflow-x-auto pb-1">
          {tabs.map(([id, label, badge]) => (
            <button key={id} onClick={() => setTab(id)} className={`shrink-0 rounded-full px-3.5 py-1.5 text-xs font-bold ${tab === id ? 'bg-green-600 text-white' : 'bg-white text-green-800 dark:bg-night-600 dark:text-white'}`}>
              {label}{badge && <span className="ml-1.5 rounded-full bg-white/25 px-1.5 text-[10px]">{badge}</span>}</button>))}
        </div>
        {tab === 'overview' && <OverviewTab go={setTab} />}
        {tab === 'queue' && <QueueTab />}
        {tab === 'incidents' && <IncidentsTab />}
        {tab === 'find' && <FindTab />}
        {tab === 'reconcile' && <ReconcileTab />}
        {tab === 'wallet' && <WalletTab />}
      </div>
    </div>
  )
}
